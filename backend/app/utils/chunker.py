from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.config import DEFAULT_CHUNK_OVERLAP, DEFAULT_CHUNK_SIZE

# Separators ordered by priority — Q&A and list boundaries split before sentence boundaries.
# This preserves Q&A pairs and numbered items as coherent units.
SEPARATORS = [
    # FAQ / Q&A patterns (highest priority)
    r"\n\d+[\.\、\)）]\s",           # "1. ", "2、", "3）"
    r"\n[一二三四五六七八九十]+[、．.]\s",  # "一、", "二."
    r"\n[（\(]\d+[）\)]\s",           # "（1）", "(2)"
    r"\nQ\d*[：:]\s",                # "Q1:", "Q："
    r"\nA\d*[：:]\s",                # "A1:", "A："
    r"\n问[：:]\s",                  # "问："
    r"\n答[：:]\s",                  # "答："
    # Section headers
    r"\n第[一二三四五六七八九十\d]+[章节条款][：:\s]",
    r"\n[一二三四五六七八九十]+[、,，]\s",
    # Standard separators
    "\n\n",
    "\n",
    "。",
    "；",
    ". ",
    "; ",
    " ",
    "",
]


def create_splitter(
    chunk_size: int = DEFAULT_CHUNK_SIZE, chunk_overlap: int = DEFAULT_CHUNK_OVERLAP
):
    return RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=SEPARATORS,
        keep_separator=True,
    )


def chunk_text(
    text: str, chunk_size: int | None = None, chunk_overlap: int | None = None
) -> list[str]:
    kwargs = {}
    if chunk_size:
        kwargs["chunk_size"] = chunk_size
    if chunk_overlap:
        kwargs["chunk_overlap"] = chunk_overlap
    splitter = create_splitter(**kwargs)
    return splitter.split_text(text)
