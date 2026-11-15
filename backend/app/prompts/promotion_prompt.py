"""阅读推广提示词：书评、荐书文案与读书会策划案，kind 取值与 `promotion_service.KINDS` 一致。"""

from __future__ import annotations

from app.prompts.loader import load_prompt


SYSTEM = load_prompt("promotion", "system.md")

PROMPTS = {
    "review": load_prompt("promotion", "review.md"),
    "recommendation": load_prompt("promotion", "recommendation.md"),
    "activity": load_prompt("promotion", "activity.md"),
}
