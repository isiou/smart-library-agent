"""经过校验的图书馆流程卡片"""

from __future__ import annotations

from typing import Literal

from langchain_core.tools import tool

from app.utils.context import get_cards_collector


_WORKFLOWS = {
    "find_book": {
        "title": "寻找一本书",
        "steps": [
            {"title": "咨询需求", "description": "确认书名、作者或主题", "to": None},
            {
                "title": "检索书目",
                "description": "按书名、作者或 ISBN 查找",
                "to": "/books",
            },
            {
                "title": "查看详情",
                "description": "核对版本、索书号与馆藏状态",
                "to": None,
            },
            {
                "title": "到馆定位",
                "description": "按馆藏位置和索书号前往书架",
                "to": None,
            },
            {
                "title": "人工借阅",
                "description": "携书到服务台或自助设备办理",
                "to": None,
            },
        ],
    }
}


@tool
async def get_library_workflow(workflow_id: Literal["find_book"] = "find_book") -> str:
    """
    工具作用：展示从咨询需求到人工借阅的结构化找书流程卡。
    使用条件：读者询问如何找书、如何从书名到馆藏架位，或需要概括找书办理步骤时调用。
    参数与可选：`workflow_id` 固定为 `find_book`，流程节点由应用维护。
    返回值：返回一行展示确认；卡片提供可点击的馆藏检索步骤。
    失败与边界：不要自拟、增删或重排官方流程节点；此工具不检索具体书目或实时架位。
    """
    workflow = _WORKFLOWS[workflow_id]
    collector = get_cards_collector()
    if collector is not None:
        collector.publish("workflow", workflow_id, [{"id": workflow_id, **workflow}])
    return f"已展示「{workflow['title']}」流程图，请简要说明各步骤并提示读者可在检索步骤打开馆藏检索。"
