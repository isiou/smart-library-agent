"""对话附件原始文件的存储接口；当前落本地，后续可替换为 OSS 实现。

`storage_key` 由附件服务生成（UUID + 原后缀），不接受客户端输入。本地实现把
键限制在 `ATTACHMENT_STORAGE_DIR` 之下，避免任何拼接路径逃出存储根目录。
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol

from app.config import ATTACHMENT_STORAGE_DIR


_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,96}(?:\.[A-Za-z0-9]{1,10})?$")


class AttachmentStorage(Protocol):
    """附件原始字节的读写接口；换成 OSS 时实现同一组方法即可。"""

    def save(self, key: str, data: bytes) -> None: ...

    def load(self, key: str) -> bytes: ...

    def delete(self, key: str) -> None: ...


class LocalAttachmentStorage:
    """把附件写到本地数据目录，键名直接作为文件名。"""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        if not _KEY_RE.fullmatch(key or ""):
            raise ValueError("附件存储键无效")
        path = (self.root / key).resolve()
        root = self.root.resolve()
        if root != path.parent:
            raise ValueError("附件存储键越界")
        return path

    def save(self, key: str, data: bytes) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def load(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        self._path(key).unlink(missing_ok=True)


_storage: AttachmentStorage = LocalAttachmentStorage(ATTACHMENT_STORAGE_DIR)


def get_storage() -> AttachmentStorage:
    """返回当前存储实现；测试可替换模块级 `_storage`。"""
    return _storage
