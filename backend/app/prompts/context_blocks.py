"""每轮注入的上下文块与字面标记，改动须同步相关服务与前端"""

ATTACHMENT_HEADER = "[用户上传的文件：{name}]"
ATTACHMENT_FALLBACK_NAME = "附件"
IMAGE_ATTACHMENT_HEADER = "[用户上传的图片：{names}]"
IMAGE_ATTACHMENT_NOTE = (
    "图片随本轮问题一并提供。请依据图片中真实可见的内容作答；"
    "看不清或图片未包含的信息要明确说明，不得凭文件名或常识补造。"
)

WEB_SEARCH_GRANT = """
[本轮允许联网搜索]
读者已为本轮开启联网搜索。馆藏目录、规章与特藏之外的信息，例如活动详情、外部资料与最新动态，可以使用联网搜索与网页抓取工具补充。回答中必须标明信息来源与时效，不得把网络内容说成馆藏资源。"""

SERVER_WEB_SEARCH_NOTE = """
[联网方式]
本轮的联网检索与网页阅读由服务端的 deepseek_web_search 与 deepseek_read_url 完成，不需要也不允许调用 search_web 或 fetch_web_page。回答中的来源以服务端返回的引用链接为准。"""

USER_QUESTION_MARKER = "[用户当前问题]"

READER_PROFILE_HEADER = "[读者画像 — 用于个性化推荐]"
READER_LINE_IDENTITY = "当前读者: {name}（{role}）"
READER_LINE_DEPARTMENT = "院系: {value}"
READER_LINE_MAJOR = "专业: {value}"
READER_LINE_INTERESTS = "兴趣: {value}"
READER_HISTORY_HEADER = "[阅读历史与偏好]"
READER_PROFILE_FOOTER = (
    "请根据以上读者画像进行个性化图书推荐。推荐时说明推荐理由，"
    "并指出理由与读者专业、偏好或借阅历史的具体关联，不要简单罗列书名。"
)

LIFECYCLE_HEADER = "[读者生命周期 — 服务阶段：{label}]"
LIFECYCLE_FOCUS_HEADER = "本阶段服务重点："
LIFECYCLE_TOOLS_PREFIX = "优先考虑的工具："
LIFECYCLE_CAUTION_PREFIX = "注意："
LIFECYCLE_IDENTITY_PREFIX = "专业背景："


def attachment_block(name: str | None, text: str) -> str:
    """构造排在本轮上下文最前的附件正文块

    Args:
        name: 附件文件名（缺失时用兜底名）
        text: 抽取出的附件正文

    Returns:
        文本结果
    """
    return f"{ATTACHMENT_HEADER.format(name=name or ATTACHMENT_FALLBACK_NAME)}\n{text}"
