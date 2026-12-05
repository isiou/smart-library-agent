"""读者生命周期阶段的服务指引生成"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from app.prompts.context_blocks import (
    LIFECYCLE_CAUTION_PREFIX,
    LIFECYCLE_FOCUS_HEADER,
    LIFECYCLE_HEADER,
    LIFECYCLE_IDENTITY_PREFIX,
    LIFECYCLE_TOOLS_PREFIX,
)
from app.utils.datetimes import now_local_naive


# 生命周期阶段标识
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
    """阶段服务重点与工具偏好"""

    key: str
    label: str
    # 阶段服务重点
    focus: tuple[str, ...]
    # 阶段优先工具
    preferred_tools: tuple[str, ...] = ()
    # 阶段特有行为约束
    cautions: tuple[str, ...] = field(default=())

    def to_dict(self) -> dict:
        """转换为可序列化字典

        Returns:
            字典结果
        """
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
        preferred_tools=(
            "search_knowledge_base",
            "get_book_location",
            "recommend_books",
        ),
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
        preferred_tools=(
            "recommend_books",
            "search_knowledge_base",
            "generate_reading_promotion",
        ),
    ),
    SENIOR: LifecycleStage(
        key=SENIOR,
        label="大四（毕业产出期）",
        focus=(
            "毕业论文/设计的全流程文献支持",
            "学术成果的整理、归档与知识遗产保存",
            "毕业季荐读与校友身份的衔接",
        ),
        preferred_tools=(
            "recommend_books",
            "search_books",
            "search_special_collections",
        ),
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
            "search_special_collections",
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
            "get_collection_insights",
            "search_special_collections",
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
        preferred_tools=("search_special_collections", "generate_reading_promotion"),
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
    """将年级与角色映射到生命周期阶段

    Args:
        grade: 参数值
        role: 参数值
        now: 参数值

    Returns:
        处理结果
    """
    year = (now or now_local_naive()).year

    if role == "teacher":
        return STAGES[FACULTY]
    if role == "admin":
        return STAGES[FACULTY]

    raw = (grade or "").strip()
    if not raw:
        return STAGES[UNKNOWN]

    # 显式阶段标签样例
    for label, key in _LABEL_MAP.items():
        if label in raw:
            return STAGES[key]

    # 入学年份格式样例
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

    years_in = year - enrolled + 1  # 入学当年为第一阶段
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
    """渲染当前阶段的服务指引

    Args:
        stage: 参数值
        department: 参数值
        major: 参数值

    Returns:
        文本结果
    """
    who = "、".join(p for p in (department, major) if p)
    lines = [LIFECYCLE_HEADER.format(label=stage.label)]
    if who:
        lines.append(f"{LIFECYCLE_IDENTITY_PREFIX}{who}")
    lines.append(LIFECYCLE_FOCUS_HEADER)
    lines.extend(f"- {item}" for item in stage.focus)
    if stage.preferred_tools:
        lines.append(LIFECYCLE_TOOLS_PREFIX + "、".join(stage.preferred_tools))
    for caution in stage.cautions:
        lines.append(f"{LIFECYCLE_CAUTION_PREFIX}{caution}")
    return "\n".join(lines)


def stage_for_user(user) -> LifecycleStage:
    """包装用户对象为生命周期读者

    Args:
        user: 用户参数

    Returns:
        处理结果
    """
    if user is None:
        return STAGES[UNKNOWN]
    return infer_stage(getattr(user, "grade", None), getattr(user, "role", None))
