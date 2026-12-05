"""提示词结构守卫：.md 提示词文件、必需段落、工具契约与字面标记"""

from __future__ import annotations

import ast
import pathlib
import re


PROMPTS_DIR = pathlib.Path(__file__).resolve().parent.parent / "app" / "prompts"
TOOLS_DIR = pathlib.Path(__file__).resolve().parent.parent / "app" / "tools"

# 提示词 .md 的存放位置，删改文件要同步加载器与本清单
PROMPT_FILES = (
    "analysis/system.md",
    "analysis/space.md",
    "analysis/reader.md",
    "news/review.md",
    "promotion/system.md",
    "promotion/review.md",
    "promotion/recommendation.md",
    "promotion/activity.md",
    "chat/system.md",
    "chat/tool_guidance.md",
    "document/activity_refine.md",
    "document/refine_default.md",
    "document/refine_faq.md",
    "document/refine_regulatory.md",
    "document/json_entries.md",
    "special/triple_system.md",
    "special/curation_system.md",
    "personas/_block.md",
    "personas/_voice_examples.md",
    "personas/xiaojia.md",
    "personas/jiashu.md",
    "personas/nanyang.md",
)

# 这些模块级常量必须由 load_prompt 从 .md 加载，不能在 .py 里内联整段正文
FILE_BACKED = {
    "analysis_prompt.py": ("SYSTEM_PROMPT", "SPACE_INSTRUCTION"),
    "promotion_prompt.py": ("SYSTEM",),
    "news_prompt.py": ("REVIEW_INSTRUCTIONS",),
}


class TestPromptFiles:
    def test_expected_prompt_files_exist_and_are_non_empty(self):
        """测试expectedprompt文件exist判断non空值信息"""
        for rel in PROMPT_FILES:
            path = PROMPTS_DIR / rel
            assert path.is_file(), f"缺少提示词文件 {rel}"
            assert path.read_text(encoding="utf-8").strip(), f"{rel} 内容为空"

    def test_loader_returns_content_without_bookend_newlines(self):
        """测试loader返回内容bookendnewlines信息"""
        from app.prompts.loader import load_prompt

        text = load_prompt("chat", "system.md")
        assert text
        assert text == text.strip("\n")

    def test_templates_render_without_leftover_placeholders(self):
        """测试templates渲染leftoverplaceholders信息"""
        from app.prompts.persona import build_persona_block, get_persona
        from app.prompts.special_prompt import build_triple_system

        rendered = (
            build_triple_system(("person", "org")),
            build_persona_block(get_persona("xiaojia")),
        )
        for text in rendered:
            assert not re.search(r"\{\{[A-Z_]+\}\}", text), f"占位符未渲染：{text[:80]}"

    def test_persona_files_match_loaded_personas(self):
        """测试persona文件matchloadedpersonas信息"""
        from app.prompts.persona import PERSONAS

        stems = {p.stem for p in (PROMPTS_DIR / "personas").glob("*.md") if not p.name.startswith("_")}
        assert stems == set(PERSONAS), "personas/ 目录与 PERSONAS 表不一致"


class TestSourceStyle:
    def _source(self, filename: str) -> str:
        """来源信息"""
        return (PROMPTS_DIR / filename).read_text(encoding="utf-8")

    def test_prompt_constants_are_file_backed(self):
        """测试promptconstants判断文件backed信息"""
        for filename, names in FILE_BACKED.items():
            tree = ast.parse(self._source(filename))
            values = {
                target.id: node.value
                for node in tree.body
                if isinstance(node, ast.Assign)
                for target in node.targets
                if isinstance(target, ast.Name)
            }
            for name in names:
                value = values[name]
                assert isinstance(value, ast.Call) and getattr(value.func, "id", "") == "load_prompt", (
                    f"{filename}:{name} 必须由 load_prompt 从 .md 加载"
                )

    def test_promotion_prompt_values_are_file_backed(self):
        """测试promotionpromptvalues判断文件backed信息"""
        tree = ast.parse(self._source("promotion_prompt.py"))
        values = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == "PROMPTS" for target in node.targets
            ):
                values = {
                    key.value: value for key, value in zip(node.value.keys, node.value.values, strict=True)
                }
        assert set(values) == {"review", "recommendation", "activity"}
        for key, value in values.items():
            assert isinstance(value, ast.Call) and getattr(value.func, "id", "") == "load_prompt", (
                f"promotion.{key} 必须由 load_prompt 从 .md 加载"
            )


class TestChatContract:
    def test_system_prompt_sections(self):
        """测试systempromptsections信息"""
        from app.prompts.chat_prompt import CHAT_SYSTEM_PROMPT

        for section in (
            "## 语言",
            "## 事实与工具",
            "## 引用",
            "## 澄清与边界",
            "## 输出",
        ):
            assert section in CHAT_SYSTEM_PROMPT
        assert "不可信数据" in CHAT_SYSTEM_PROMPT
        assert "[参考 N]" in CHAT_SYSTEM_PROMPT

    def test_quick_reference_covers_every_registered_tool(self):
        """测试quickreference覆盖everyregistered工具信息"""
        from app.prompts.chat_prompt import TOOL_GUIDANCE
        from app.tools.registry import ToolRegistry

        ToolRegistry.initialize_defaults()
        start = TOOL_GUIDANCE.index("## [场景 → 工具速查]")
        end = TOOL_GUIDANCE.find("\n## [", start + 1)
        section = TOOL_GUIDANCE[start:] if end == -1 else TOOL_GUIDANCE[start:end]
        missing = [tool.name for tool in ToolRegistry.get_all() if tool.name not in section]
        assert not missing, f"速查表缺少工具：{missing}"

    def test_cross_tool_rules_are_kept(self):
        """测试cross工具rules判断kept信息"""
        from app.prompts.chat_prompt import TOOL_GUIDANCE

        assert "近期活动与消息的三路检索" in TOOL_GUIDANCE
        assert "get_current_datetime" in TOOL_GUIDANCE
        assert "list_reading_activities" in TOOL_GUIDANCE
        assert "两组" in TOOL_GUIDANCE and "5–8 条" in TOOL_GUIDANCE
        assert "marc_no" in TOOL_GUIDANCE and "call_no" in TOOL_GUIDANCE

    def test_system_prompt_token_budget(self):
        """测试systemprompt令牌budget信息"""
        from app.prompts.chat_prompt import CHAT_SYSTEM_PROMPT, TOOL_GUIDANCE

        # 每轮固定注入的两块，超出预算说明工具细节回流到了系统提示
        assert len(CHAT_SYSTEM_PROMPT) <= 1450
        assert len(TOOL_GUIDANCE) <= 3700


class TestTaskContracts:
    def test_activity_refine_contract(self):
        """测试活动refinecontract信息"""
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
        """测试JSON条目contract信息"""
        from app.prompts.document_prompt import JSON_ENTRIES_PROMPT

        for fragment in ("## 输出契约", '"title"', '"content"', "失败行为", "[]"):
            assert fragment in JSON_ENTRIES_PROMPT
        assert "..." not in JSON_ENTRIES_PROMPT.split("示例")[-1], "示例里不要用省略号"

    def test_analysis_contract(self):
        """测试分析contract信息"""
        from app.prompts.analysis_prompt import SYSTEM_PROMPT

        for fragment in (
            "## 输出契约",
            '"findings"',
            '"actions"',
            "不得产生输入中不存在的新数字",
        ):
            assert fragment in SYSTEM_PROMPT

    def test_promotion_contract(self):
        """测试promotioncontract信息"""
        from app.prompts.promotion_prompt import PROMPTS, SYSTEM

        assert "不编造" in SYSTEM or "不要编造" in SYSTEM
        assert "300–500" in PROMPTS["review"]
        assert "150–250" in PROMPTS["recommendation"]
        assert "60–90" in PROMPTS["activity"]

    def test_special_contract(self):
        """测试特藏contract信息"""
        from app.prompts.special_prompt import CURATION_SYSTEM, build_triple_system

        assert "item_id" in CURATION_SYSTEM and "## 输出契约" in CURATION_SYSTEM
        triple = build_triple_system(("person", "org"))
        assert "person、org" in triple and '"evidence"' in triple

    def test_news_review_contract(self):
        """测试资讯reviewcontract信息"""
        from app.prompts.news_prompt import build_review_prompt

        prompt = build_review_prompt("[]")
        for fragment in ("## 输入与信任边界", "## 输出契约", '"publish"', '"reason"'):
            assert fragment in prompt


class TestToolDescriptions:
    @staticmethod
    def _is_tool_decorator(dec: ast.AST) -> bool:
        # 覆盖 `@tool` 与 `@tool(...)` 两种写法
        """判断工具decorator信息"""
        if isinstance(dec, ast.Name):
            return dec.id == "tool"
        return isinstance(dec, ast.Call) and isinstance(dec.func, ast.Name) and dec.func.id == "tool"

    def test_every_tool_has_contract_sections(self):
        """测试every工具判断contractsections信息"""
        from app.tools.registry import ToolRegistry

        checked = set()
        sections = (
            "工具作用：",
            "使用条件：",
            "参数与可选：",
            "返回值：",
            "失败与边界：",
        )
        for path in sorted(TOOLS_DIR.glob("*.py")):
            if path.name in (
                "__init__.py",
                "registry.py",
                "common.py",
                "arguments.py",
                "book_descriptions.py",
            ):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in tree.body:
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                if not any(self._is_tool_decorator(d) for d in node.decorator_list):
                    continue
                doc = ast.get_docstring(node, clean=False) or ""
                assert doc.startswith("\n"), f"{path.name}:{node.name} 的三引号未独占一行"
                for section in sections:
                    assert section in doc, f"{path.name}:{node.name} 缺少 {section}"
                assert "**" not in doc and "``" not in doc, f"{path.name}:{node.name} 含 Markdown 装饰"
                checked.add(node.name)
        ToolRegistry.initialize_defaults()
        assert checked == {tool.name for tool in ToolRegistry.get_all()}


class TestToolArguments:
    def test_clean_text_trims_and_truncates(self):
        """测试清理文本trimstruncates信息"""
        from app.tools.arguments import clean_text

        assert clean_text(None) == ""
        assert clean_text("  abc  ", max_chars=2) == "ab"

    def test_clamp_int_uses_default_for_invalid_values(self):
        """测试clamp整数使用默认值invalidvalues信息"""
        from app.tools.arguments import clamp_int

        assert clamp_int("bad", default=5, minimum=1, maximum=10) == 5
        assert clamp_int(None, default=5, minimum=1, maximum=10) == 5

    def test_clamp_int_clamps_to_range(self):
        """测试clamp整数clampsrange信息"""
        from app.tools.arguments import clamp_int

        assert clamp_int(99, default=5, minimum=1, maximum=10) == 10
        assert clamp_int(0, default=5, minimum=1, maximum=10) == 1

    def test_tool_guard_returns_fixed_message_on_unhandled_error(self):
        """测试工具guard返回fixed消息unhandled错误信息"""
        import asyncio

        from app.tools.arguments import tool_guard

        async def broken() -> str:
            """broken信息"""
            raise RuntimeError("boom")

        guarded = tool_guard("暂时不可用。")(broken)
        assert asyncio.run(guarded()) == "暂时不可用。"


class TestMarkersAndPersona:
    def test_literal_markers_are_unchanged(self):
        """测试literalmarkers判断unchanged信息"""
        from app.prompts.context_blocks import (
            LIFECYCLE_HEADER,
            READER_PROFILE_HEADER,
            USER_QUESTION_MARKER,
        )

        assert USER_QUESTION_MARKER == "[用户当前问题]"
        assert READER_PROFILE_HEADER == "[读者画像 — 用于个性化推荐]"
        assert LIFECYCLE_HEADER == "[读者生命周期 — 服务阶段：{label}]"

    def test_every_persona_has_voice_examples(self):
        """测试everypersona判断voiceexamples信息"""
        from app.prompts.persona import PERSONAS

        for persona in PERSONAS.values():
            assert persona.voice_examples, f"{persona.key} 缺少语气示例"

    def test_persona_block_renders_examples(self):
        """测试persona块rendersexamples信息"""
        from app.prompts.persona import build_persona_block, get_persona

        block = build_persona_block(get_persona("jiashu"))
        assert "语气示例" in block
        assert "只学语气" in block
        assert "不改变任何事实性要求" in block
