"""全生命周期读者服务（Tier 1.3）。

赛题方向「（二）3 全生命周期读者服务」：从入学到毕业，提供分阶段的陪伴式服务。

The data already existed — ``User.grade`` / ``department`` / ``major`` — but nothing
ever used it to change behaviour: every reader got the same prompt and the same tool
guidance. This module turns those columns into an explicit stage plus the concrete
service focus for that stage, and renders a prompt block the agent receives.

Stage inference deliberately accepts both encodings seen in real data:
  * a matriculation year ("2023", "23")  → computed against the current year
  * an explicit label ("大一" … "大四", "研一", "研究生", "教师")
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime


# 阶段标识
FRESHMAN = "freshman"
SOPHOMORE = "sophomore"
JUNIOR = "junior"
SENIOR = "senior"
GRADUATE = "graduate"
FACULTY = "faculty"
ALUMNI = "alumni"
UNKNOWN = "unknown"


@dataclass(frozen=True)
class LifecycleStage:
    key: str
    label: str
    # 该阶段读者服务的重点（会渲染进 prompt）
    focus: tuple[str, ...]
    # 该阶段应优先使用的工具
    preferred_tools: tuple[str, ...] = ()
    # 该阶段特有的提示（给 Agent 的行为约束）
    cautions: tuple[str, ...] = field(default=())

    def to_dict(self) -> dict:
        return {
            "stage": self.key,
            "label": self.label,
            "focus": list(self.focus),
            "preferred_tools": list(self.preferred_tools),
            "cautions": list(self.cautions),
        }


STAGES: dict[str, LifecycleStage] = {
    FRESHMAN: LifecycleStage(
        key=FRESHMAN,
        label="新生（入学适应期）",
        focus=(
            "入馆教育与空间认知：楼层、自习区、研讨间的分布",
            "借阅规则、办证与开放时间等基础服务说明",
            "通识类入门书目的引导式荐读，降低选择压力",
        ),
        preferred_tools=("search_knowledge_base", "get_book_location", "recommend_books"),
        cautions=("避免使用专业术语与内部编号（如 marc_no、索书号）而不加解释。",),
    ),
    SOPHOMORE: LifecycleStage(
        key=SOPHOMORE,
        label="大二（专业入门期）",
        focus=(
            "结合专业方向的课程参考书与拓展阅读",
            "学科基础知识图谱的搭建与文献检索入门",
            "阅读兴趣的稳定化，形成个人阅读偏好",
        ),
        preferred_tools=("recommend_books", "search_books", "search_knowledge_base"),
    ),
    JUNIOR: LifecycleStage(
        key=JUNIOR,
        label="大三（学术能力建构期）",
        focus=(
            "学术能力画像：借阅结构与专业方向的匹配度分析",
            "研究热点探测与文献综述的辅助",
            "竞赛、科创项目相关的资源与空间需求",
        ),
        preferred_tools=("recommend_books", "search_knowledge_base", "generate_reading_promotion"),
    ),
    SENIOR: LifecycleStage(
        key=SENIOR,
        label="大四（毕业产出期）",
        focus=(
            "毕业论文/设计的全流程文献支持",
            "学术成果的整理、归档与知识遗产保存",
            "毕业季荐读与校友身份的衔接",
        ),
        preferred_tools=("recommend_books", "search_books", "special_collection_search"),
    ),
    GRADUATE: LifecycleStage(
        key=GRADUATE,
        label="研究生（深度研究期）",
        focus=(
            "专题文献的深度检索与综述生成",
            "特藏与地方文献的挖掘利用",
            "跨库资源的检索策略支持",
        ),
        preferred_tools=(
            "special_collection_search",
            "search_knowledge_base",
            "recommend_books",
        ),
    ),
    FACULTY: LifecycleStage(
        key=FACULTY,
        label="教师（教学科研期）",
        focus=(
            "课程参考书目的配置与荐购",
            "科研文献与特藏资源的支持",
            "阅读推广与社群活动的策划协作",
        ),
        preferred_tools=(
            "generate_reading_promotion",
            "collection_insights",
            "special_collection_search",
        ),
    ),
    ALUMNI: LifecycleStage(
        key=ALUMNI,
        label="校友（知识传承期）",
        focus=(
            "校友与在校生的知识传承与跨代际阅读交流",
            "校史与特藏资源的回顾性利用",
            "面向校友的阅读活动与社群连接",
        ),
        preferred_tools=("special_collection_search", "generate_reading_promotion"),
    ),
    UNKNOWN: LifecycleStage(
        key=UNKNOWN,
        label="读者",
        focus=("通用馆藏检索、规章查询与个性化荐书",),
        preferred_tools=("search_books", "search_knowledge_base", "recommend_books"),
    ),
}


_LABEL_MAP = {
    "大一": FRESHMAN,
    "大二": SOPHOMORE,
    "大三": JUNIOR,
    "大四": SENIOR,
    "研一": GRADUATE,
    "研二": GRADUATE,
    "研三": GRADUATE,
    "硕士": GRADUATE,
    "博士": GRADUATE,
    "研究生": GRADUATE,
    "教师": FACULTY,
    "老师": FACULTY,
    "教职工": FACULTY,
    "校友": ALUMNI,
}


def infer_stage(grade: str | None, role: str | None = None, *, now: datetime | None = None) -> LifecycleStage:
    """Map a stored ``grade`` (and ``role``) onto a lifecycle stage."""
    year = (now or datetime.now(UTC)).year

    if role == "teacher":
        return STAGES[FACULTY]
    if role == "admin":
        return STAGES[FACULTY]

    raw = (grade or "").strip()
    if not raw:
        return STAGES[UNKNOWN]

    # explicit label, possibly with a suffix like "大二在读"
    for label, key in _LABEL_MAP.items():
        if label in raw:
            return STAGES[key]

    # matriculation year: 2023 / 2023级 / 23
    #
    # The four-digit form is matched first, and the two-digit form must be a
    # standalone number. A single alternation `(20\d{2}|\d{2})` matches "19" inside
    # "1980", silently turning an implausible value (1980) into a plausible one (2019
    # → alumni) instead of falling back to "reader".
    four = re.search(r"(20\d{2})", raw)
    if four:
        enrolled = int(four.group(1))
    else:
        two = re.search(r"(?<!\d)(\d{2})(?!\d)", raw)
        if not two:
            return STAGES[UNKNOWN]
        enrolled = int(two.group(1)) + 2000

    if not (1990 <= enrolled <= year + 1):
        return STAGES[UNKNOWN]

    years_in = year - enrolled + 1  # 入学当年 = 第 1 年
    if years_in <= 1:
        return STAGES[FRESHMAN]
    if years_in == 2:
        return STAGES[SOPHOMORE]
    if years_in == 3:
        return STAGES[JUNIOR]
    if years_in == 4:
        return STAGES[SENIOR]
    if years_in <= 6:
        return STAGES[GRADUATE]
    return STAGES[ALUMNI]


def build_lifecycle_block(
    stage: LifecycleStage, *, department: str | None = None, major: str | None = None
) -> str:
    """Render the stage guidance injected into the agent's context.

    Mirrors the ``[读者画像 — 用于个性化推荐]`` convention in
    ``agent_service._build_user_context``: a literal marker the system prompt can
    point at, followed by the summary.
    """
    who = "、".join(p for p in (department, major) if p)
    lines = [f"[读者生命周期 — 服务阶段：{stage.label}]"]
    if who:
        lines.append(f"专业背景：{who}")
    lines.append("本阶段服务重点：")
    lines.extend(f"- {item}" for item in stage.focus)
    if stage.preferred_tools:
        lines.append("优先考虑的工具：" + "、".join(stage.preferred_tools))
    for caution in stage.cautions:
        lines.append(f"注意：{caution}")
    return "\n".join(lines)


def stage_for_user(user) -> LifecycleStage:
    """Convenience wrapper for an ORM ``User`` (or ``None`` for a guest)."""
    if user is None:
        return STAGES[UNKNOWN]
    return infer_stage(getattr(user, "grade", None), getattr(user, "role", None))
