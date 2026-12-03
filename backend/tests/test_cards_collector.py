"""通用卡片收集器：表单与图片卡片的发布、去重与上限"""

from app.utils.context import CardCollector


def test_publish_form_card_merges_and_limits():
    """同一来源的表单卡片只发布一次"""
    collector = CardCollector()
    assert collector.publish("form", "ask", [{"id": "f1", "title": "需求"}]) is True
    assert collector.publish("form", "ask", [{"id": "f2", "title": "重复"}]) is False
    cards = collector.items
    assert len(cards) == 1
    assert cards[0]["kind"] == "form"
    assert cards[0]["items"] == [{"id": "f1", "title": "需求"}]


def test_publish_respects_total_card_limit():
    """卡片总数达到上限后拒绝继续发布"""
    collector = CardCollector()
    for index in range(6):
        assert (
            collector.publish("web_images", f"page-{index}", [{"id": str(index)}])
            is True
        )
    assert collector.publish("form", "ask", [{"id": "late"}]) is False
    assert len(collector.items) == 6
