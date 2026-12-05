"""`_tool_step_summary` 的判定边界，误判不会报错，只会把成功的检索说成未能完成"""

from __future__ import annotations

import pytest

from app.routers.chat import _tool_result_status, _tool_step_summary


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("活动查询失败：<class 'TimeoutError'>", "本次未能完成"),
        ("记录偏好失败：[科幻]，请稍后重试", "本次未能完成"),
        ("无法记录偏好：当前为游客模式，登录后才会持久化记忆", "本次未能完成"),
        ("Error: upstream 500", "本次未能完成"),
        ("未找到相关图书", "没有找到匹配内容"),
        (
            "特藏库中未找到与「建窑」相关的内容。\n可以换个说法再试。",
            "没有找到匹配内容",
        ),
        ("暂时没有找到匹配的图书推荐", "没有找到匹配内容"),
        (
            "当前馆藏数据未发现明显问题（无高需求低供给、无长期闲置、无重复编目）。",
            "没有找到匹配内容",
        ),
        # 实际工具返回的空结果文案：这些原先都落进“已完成”，用户看到工具“跑完了”却没有任何结果提示
        ("未在知识库中找到相关信息", "没有找到匹配内容"),
        ("未在知识库或规章制度中找到相关信息", "没有找到匹配内容"),
        (
            "目前没有即将开始的活动。可以到「活动中心」页面查看完整列表。",
            "没有找到匹配内容",
        ),
        (
            "暂未在图书馆已发布的最新消息中找到相关内容。可以尝试更换关键词。",
            "没有找到匹配内容",
        ),
        # 未登录/未授权不是“没有结果”，是这次调用根本没执行
        ("空间使用分析需要登录后使用。", "本次未能完成"),
        (
            "阅读推广内容生成需要登录后使用（游客模式下不保存生成结果）。",
            "本次未能完成",
        ),
        # 功能未启用同样是“没执行”，不是成功跑完
        (
            "官网内容同步未启用，阅读活动档案暂不可用；活动中心的排期活动仍可查询。",
            "本次未能完成",
        ),
        # 在线目录失败要说明原因，不能只剩一句“本次未能完成”
        ("在线目录请求超时，请稍后重试", "在线目录响应超时"),
        ("在线目录暂时不可用，请稍后重试", "在线目录暂不可用"),
        ("在线目录拒绝了本次请求", "在线目录拒绝请求"),
        ("在线目录返回了无法识别的响应", "在线目录响应异常"),
        ("在线目录检索失败：检索词过长", "在线目录检索失败"),
        # catalog_service 空/坏响应的四条逐字文案
        ("在线目录没有返回检索数据", "在线目录暂不可用"),
        ("在线目录没有返回馆藏数据", "在线目录暂不可用"),
        ("在线目录没有返回书目数据", "在线目录暂不可用"),
        ("在线目录返回了无法解析的检索结果", "在线目录响应异常"),
        # 「X暂时不可用，请稍后重试。」是 tool_guard 兜底的主流形态
        ("馆藏位置查询暂时不可用，请稍后重试。", "本次未能完成"),
        ("图书推荐暂时不可用，请稍后重试。", "本次未能完成"),
        ("知识库检索暂时不可用，请稍后重试；已有资料仍可继续浏览。", "本次未能完成"),
        ("联网搜索服务暂时不可用，请稍后重试", "本次未能完成"),
        # 「X失败，请稍后重试。」失败后没有冒号，直接跟标点续行
        ("阅读活动查询失败，请稍后重试。", "本次未能完成"),
        ("生成简介失败，请稍后重试。", "本次未能完成"),
        (
            "无法读取这张图片：下载失败、图片格式不受支持，或图片站点拒绝了请求。",
            "本次未能完成",
        ),
        # 「出错」也是失败词（联网搜索/网页抓取的上游错误提示）
        ("在线搜索出错 (HTTP 403)：blocked by policy", "本次未能完成"),
        ("网页抓取服务未启用，请改用馆内资料回答", "本次未能完成"),
        # 回归绊线：空数据失败：暂时没有 ≠ 暂时没有找到，此前落“已完成”
        ("暂时没有图书推荐数据。请稍后重试。", "没有找到匹配内容"),
        ("在线目录暂时没有可取回的推荐数据。请稍后重试。", "没有找到匹配内容"),
    ],
)
def test_negative_shapes(content: str, expected: str):
    """测试negativeshapes信息"""
    assert _tool_step_summary(content) == expected


@pytest.mark.parametrize(
    "content",
    [
        # 书名本身含“失败”：一次成功的检索不能被说成本次未能完成
        "- 《失败学》\n  作者: 某某\n  简介: 暂无简介",
        # 书名含“错误”：同理不能被失败词误伤
        "- 《错误的行为》\n  作者: 理查德·塞勒",
        # 字段值里的“暂无”不是“没有结果”
        "《活着》的详细信息\n  作者: 余华\n  简介: 暂无简介",
        # 成功文本的第二个分句里出现“未找到”
        "已记录偏好\n提示：未找到匹配的历史记录时会自动新建。",
        # 抓取完成但正文为空：这是一次完成的调用，不是失败
        "已抓取「服务指南」，但页面没有可提取的正文。",
        "",
        "已完成，共分析 3 个类别",
    ],
)
def test_success_is_not_mislabeled(content: str):
    """测试success判断mislabeled信息"""
    assert _tool_step_summary(content) != "本次未能完成"
    assert _tool_step_summary(content) != "没有找到匹配内容"


def test_catalog_hit_is_not_a_failure():
    """成功检索以“在线目录命中”开头，不能因为前缀相同被误判为不可用"""
    content = "在线目录命中 13 条，显示前 2 条：\n- 《数据库系统概论》\n- 《分布式数据库系统概论》"
    assert _tool_step_summary(content) == "找到 2 条结果"


@pytest.mark.parametrize(
    "summary",
    [
        # 每个“在线目录 …”摘要都必须被记为 failed
        "在线目录暂不可用",
        "在线目录响应超时",
        "在线目录拒绝请求",
        "在线目录响应异常",
        "在线目录检索失败",
    ],
)
def test_catalog_summaries_map_to_failed_status(summary: str):
    """测试catalogsummaries映射failed状态"""
    assert _tool_result_status(summary) == "failed"


def test_result_count_from_leading_dashes():
    """测试结果统计leadingdashes信息"""
    content = "检索结果：\n- 《A》\n- 《B》\n- 《C》\n说明文字 - 《不算》"

    assert _tool_step_summary(content) == "找到 3 条结果"


def test_result_count_from_markdown_links():
    """官网新闻与阅读档案的结果是 Markdown 链接，不是书名号"""
    content = "共找到 2 条：\n- [通知一](https://library.xujc.com/a/page.htm)\n- [通知二](https://library.xujc.com/b/page.htm)"

    assert _tool_step_summary(content) == "找到 2 条结果"


def test_result_count_from_numbered_book_items():
    """特藏检索的条目是「1. 《题名》」编号行，不是短横线行"""
    content = "特藏检索「闽南」共 2 条：\n\n1. 《闽南方言研究》（minnan） [参考 1]\n   摘要：……\n\n2. 《闽南文化概览》（minnan） [参考 2]\n   摘要：……"

    assert _tool_step_summary(content) == "找到 2 条结果"


def test_result_count_from_numbered_plain_items():
    """联网搜索的条目是「1. 标题」编号行，条目内缩进的来源行不能重复计数"""
    content = (
        "互联网搜索「图书馆」的结果：\n\n1. 第一条结果\n   来源：某站点\n\n2. 第二条结果\n   来源：另一站点"
    )

    assert _tool_step_summary(content) == "找到 2 条结果"
