from langchain_text_splitters import RecursiveCharacterTextSplitter

from app.config import DEFAULT_CHUNK_OVERLAP, DEFAULT_CHUNK_SIZE

def create_splitter(chunk_size: int = DEFAULT_CHUNK_SIZE, chunk_overlap: int = DEFAULT_CHUNK_OVERLAP):
    return RecursiveCharacterTextSplitter(
        chunk_size=chunk_size,
        chunk_overlap=chunk_overlap,
        separators=["\n\n", "\n", "。", ". ", " ", ""],
    )


def chunk_text(text: str, chunk_size: int | None = None, chunk_overlap: int | None = None) -> list[str]:
    kwargs = {}
    if chunk_size:
        kwargs["chunk_size"] = chunk_size
    if chunk_overlap:
        kwargs["chunk_overlap"] = chunk_overlap
    splitter = create_splitter(**kwargs)
    return splitter.split_text(text)
