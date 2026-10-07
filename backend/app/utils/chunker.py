"""文本分块：按中文问答、列表与章节边界切分文档，供向量化使用。"""

from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.config import DEFAULT_CHUNK_OVERLAP, DEFAULT_CHUNK_SIZE


# 分隔符按优先级排列：问答与列表边界先于句子边界切分，这样一组问答或一个编号条目
# 不会被拆散成孤立片段。
SEPARATORS = [
    # FAQ / 问答边界（优先级最高）
    r"\n\d+[\.\、\)）]\s",  # 匹配 "1. " / "2、" / "3）"
    r"\n[一二三四五六七八九十]+[、．.]\s",  # 匹配 "一、" / "二."
    r"\n[（\(]\d+[）\)]\s",  # 匹配 "（1）" / "(2)"
    r"\nQ\d*[：:]\s",  # 匹配 "Q1:" / "Q："
    r"\nA\d*[：:]\s",  # 匹配 "A1:" / "A："
    r"\n问[：:]\s",  # 匹配 "问："
    r"\n答[：:]\s",  # 匹配 "答："
    # 章节标题
    r"\n第[一二三四五六七八九十\d]+[章节条款][：:\s]",
    r"\n[一二三四五六七八九十]+[、,，]\s",
    # 通用分隔符
    "\n\n",
    "\n",
    "。",
    "；",
    ". ",
    "; ",
    " ",
    "",
]


def create_splitter(chunk_size: int = DEFAULT_CHUNK_SIZE, chunk_overlap: int = DEFAULT_CHUNK_OVERLAP):
    return RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=SEPARATORS,
        keep_separator=True,
        is_separator_regex=True,
    )


def chunk_text(text: str, chunk_size: int | None = None, chunk_overlap: int | None = None) -> list[str]:
    kwargs = {}
    if chunk_size is not None:
        kwargs["chunk_size"] = chunk_size
    if chunk_overlap is not None:
        kwargs["chunk_overlap"] = chunk_overlap
    splitter = create_splitter(**kwargs)
    return splitter.split_text(text)
