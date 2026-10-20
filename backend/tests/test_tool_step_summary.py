"""`_tool_step_summary` 的判定边界。

这条摘要会显示在对话的过程时间线里，也会落库供历史回放。判成失败或判成空结果
都不报错，只是把一次成功的检索对用户说成「本次未能完成」—— 用户看到的就是
「工具白跑了」。真实的误判来源有两类：书名或正文里出现「失败」「暂无」这类词
（《失败学》、`简介: 暂无简介`），以及工具的成功文本里带否定措辞。

判定必须只看第一行、只认首句开头的否定词。
"""

from __future__ import annotations

import pytest

from app.routers.chat import _tool_step_summary


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        ("活动查询失败：<class 'TimeoutError'>", "本次未能完成"),
        ("记录偏好失败：[科幻]，请稍后重试", "本次未能完成"),
        ("无法记录偏好：当前为游客模式，登录后才会持久化记忆", "本次未能完成"),
        ("Error: upstream 500", "本次未能完成"),
        ("未找到相关图书", "没有找到匹配内容"),
        ("特藏库中未找到与「建窑」相关的内容。\n可以换个说法再试。", "没有找到匹配内容"),
        ("暂时没有找到匹配的图书推荐", "没有找到匹配内容"),
        ("当前馆藏数据未发现明显问题（无高需求低供给、无长期闲置、无重复编目）。", "没有找到匹配内容"),
    ],
)
def test_negative_shapes(content: str, expected: str):
    assert _tool_step_summary(content) == expected


@pytest.mark.parametrize(
    "content",
    [
        # 书名本身含「失败」：一次成功的检索不能被说成本次未能完成
        "- 《失败学》\n  作者: 某某\n  简介: 暂无简介",
        # 字段值里的「暂无」不是「没有结果」
        "《活着》的详细信息\n  作者: 余华\n  简介: 暂无简介",
        # 成功文本的第二个分句里出现「未找到」
        "已记录偏好\n提示：未找到匹配的历史记录时会自动新建。",
        "",
        "已完成，共分析 3 个类别",
    ],
)
def test_success_is_not_mislabeled(content: str):
    assert _tool_step_summary(content) != "本次未能完成"
    assert _tool_step_summary(content) != "没有找到匹配内容"


def test_result_count_from_leading_dashes():
    content = "检索结果：\n- 《A》\n- 《B》\n- 《C》\n说明文字 - 《不算》"

    assert _tool_step_summary(content) == "找到 3 条结果"
