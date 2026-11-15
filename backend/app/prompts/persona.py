"""虚拟馆员人格层：解析 `personas/` 的 .md 人格文案并渲染人格块，块前置在 `CHAT_SYSTEM_PROMPT` 之前。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.prompts.loader import load_prompt, render


PERSONAS_DIR = Path(__file__).resolve().parent / "personas"

_LIST_FIELDS = ("scenarios", "style_rules", "modalities")
_TEXT_FIELDS = ("name", "tagline", "identity", "tone", "avatar", "greeting")


@dataclass(frozen=True)
class Persona:
    """从 .md 文件解析出的人格定义。"""

    key: str
    name: str
    tagline: str
    scenarios: tuple[str, ...]
    # 人格与语气设定
    identity: str
    tone: str
    # 交互风格约束
    style_rules: tuple[str, ...]
    # 前端头像标识
    avatar: str
    # 开场白
    greeting: str
    # 语气示例：只校准表达方式，不进入 to_dict（前端不需要）
    voice_examples: tuple[str, ...] = ()
    # 多模态能力声明（前端据此显示按钮）
    modalities: tuple[str, ...] = ("text",)

    def to_dict(self) -> dict:
        """转成前端展示用的字典，不含语气示例。"""
        return {
            "key": self.key,
            "name": self.name,
            "tagline": self.tagline,
            "scenarios": list(self.scenarios),
            "identity": self.identity,
            "tone": self.tone,
            "style_rules": list(self.style_rules),
            "avatar": self.avatar,
            "greeting": self.greeting,
            "modalities": list(self.modalities),
        }


def _parse_sections(text: str) -> dict[str, str]:
    """按 `## 小节` 切分人格 .md；返回小节名 → 正文（已 strip）。"""
    sections: dict[str, str] = {}
    current: str | None = None
    buffer: list[str] = []
    for line in text.splitlines():
        if line.startswith("## "):
            if current is not None:
                sections[current] = "\n".join(buffer).strip()
            current = line[3:].strip()
            buffer = []
        elif current is not None:
            buffer.append(line)
    if current is not None:
        sections[current] = "\n".join(buffer).strip()
    return sections


def _bullets(content: str) -> tuple[str, ...]:
    """提取 `- ` 开头的列表项。"""
    return tuple(line[2:].strip() for line in content.splitlines() if line.startswith("- "))


def _paragraphs(content: str) -> tuple[str, ...]:
    """按空行切分出段落列表。"""
    return tuple(part.strip() for part in content.split("\n\n") if part.strip())


def _load_persona(path: Path) -> Persona:
    """解析单个人格 .md 文件，缺少必需小节时报错。"""
    sections = _parse_sections(path.read_text(encoding="utf-8"))
    missing = [name for name in (*_TEXT_FIELDS, *_LIST_FIELDS) if not sections.get(name)]
    if missing:
        raise ValueError(f"人格文件 {path.name} 缺少小节：{missing}")
    return Persona(
        key=path.stem,
        name=sections["name"],
        tagline=sections["tagline"],
        scenarios=_bullets(sections["scenarios"]),
        identity=sections["identity"],
        tone=sections["tone"],
        style_rules=_bullets(sections["style_rules"]),
        avatar=sections["avatar"],
        greeting=sections["greeting"],
        voice_examples=_paragraphs(sections.get("voice_examples", "")),
        modalities=_bullets(sections["modalities"]),
    )


def _load_personas() -> dict[str, Persona]:
    """按 `personas/*.md` 构建人格表；默认人格排在最前，其余按 key 排序。"""
    paths = sorted(
        (p for p in PERSONAS_DIR.glob("*.md") if not p.name.startswith("_")),
        key=lambda p: (p.stem != DEFAULT_PERSONA, p.stem),
    )
    return {path.stem: _load_persona(path) for path in paths}


DEFAULT_PERSONA = "xiaojia"

PERSONAS: dict[str, Persona] = _load_personas()


def get_persona(key: str | None) -> Persona:
    """查找人格，key 未知或为空时回退到默认人格。

    Args:
        key: 人格 key，大小写不敏感。
    """
    if not key:
        return PERSONAS[DEFAULT_PERSONA]
    return PERSONAS.get(key.strip().lower(), PERSONAS[DEFAULT_PERSONA])


def list_personas() -> list[dict]:
    """返回全部人格的展示字典，默认人格排在最前。"""
    return [p.to_dict() for p in PERSONAS.values()]


def build_persona_block(persona: Persona) -> str:
    """把人格渲染成提示词块，注入在 `CHAT_SYSTEM_PROMPT` 之前。

    Args:
        persona: 要渲染的人格。
    """
    examples = ""
    if persona.voice_examples:
        # 首尾换行是块内的拼装结构（语气示例段独立成段），文案本身在 .md 里。
        examples = (
            "\n"
            + render(
                load_prompt("personas", "_voice_examples.md"),
                EXAMPLES="\n\n".join(persona.voice_examples),
            )
            + "\n"
        )
    return render(
        load_prompt("personas", "_block.md"),
        NAME=persona.name,
        TAGLINE=persona.tagline,
        IDENTITY=persona.identity,
        TONE=persona.tone,
        SCENARIOS="、".join(persona.scenarios),
        RULES="\n".join(f"- {rule}" for rule in persona.style_rules),
        EXAMPLES=examples,
    )
