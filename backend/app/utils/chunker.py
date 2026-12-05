"""中文文档递归文本分块器"""

from app.config import DEFAULT_CHUNK_OVERLAP, DEFAULT_CHUNK_SIZE


# 按中文问答、编号列表、章节标题与标点优先级排列分隔符
SEPARATORS = [
    # 问答与编号列表边界
    r"\n\d+[\.\、\)）]\s",
    r"\n[一二三四五六七八九十]+[、．.]\s",
    r"\n[（\(]\d+[）\)]\s",
    r"\nQ\d*[：:]\s",
    r"\nA\d*[：:]\s",
    r"\n问[：:]\s",
    r"\n答[：:]\s",
    # 章节标题边界
    r"\n第[一二三四五六七八九十\d]+[章节条款][：:\s]",
    r"\n[一二三四五六七八九十]+[、,，]\s",
    # 通用段落与句末标点
    "\n\n",
    "\n",
    "。",
    "；",
    r"\. ",
    "; ",
    " ",
    "",
]


def create_splitter(chunk_size: int = DEFAULT_CHUNK_SIZE, chunk_overlap: int = DEFAULT_CHUNK_OVERLAP):
    """构造中文递归文本分块器实例

    Args:
        chunk_size: 目标分块字符数
        chunk_overlap: 相邻分块重叠字符数

    Returns:
        处理结果
    """
    from langchain_text_splitters import RecursiveCharacterTextSplitter

    return RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=SEPARATORS,
        keep_separator=True,
        is_separator_regex=True,
    )


def chunk_text(text: str, chunk_size: int | None = None, chunk_overlap: int | None = None) -> list[str]:
    """将文本切分为向量化分块列表

    Args:
        text: 待切分原文
        chunk_size: 目标分块字符数
        chunk_overlap: 相邻分块重叠字符数

    Returns:
        处理结果
    """
    kwargs = {}
    if chunk_size is not None:
        kwargs["chunk_size"] = chunk_size
    if chunk_overlap is not None:
        kwargs["chunk_overlap"] = chunk_overlap
    splitter = create_splitter(**kwargs)
    return splitter.split_text(text)
