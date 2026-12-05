"""对话附件原始文件存储接口"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Protocol

from app.config import ATTACHMENT_STORAGE_DIR


_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,96}(?:\.[A-Za-z0-9]{1,10})?$")


class AttachmentStorage(Protocol):
    """附件字节读写接口"""

    def save(self, key: str, data: bytes) -> None:
        """写入附件字节

        Args:
            key: 文本结果
            data: 数据参数
        """
        ...

    def load(self, key: str) -> bytes:
        """读取附件字节

        Args:
            key: 文本结果
        """
        ...

    def delete(self, key: str) -> None:
        """删除附件

        Args:
            key: 文本结果
        """
        ...


class LocalAttachmentStorage:
    """本地文件附件存储实现"""

    def __init__(self, root: str | Path) -> None:
        """初始化信息"""
        self.root = Path(root)

    def _path(self, key: str) -> Path:
        """校验存储键并解析本地路径"""
        if not _KEY_RE.fullmatch(key or ""):
            raise ValueError("附件存储键无效")
        path = (self.root / key).resolve()
        root = self.root.resolve()
        if root != path.parent:
            raise ValueError("附件存储键越界")
        return path

    def save(self, key: str, data: bytes) -> None:
        """写入附件字节到本地文件

        Args:
            key: 文本结果
            data: 数据参数
        """
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def load(self, key: str) -> bytes:
        """从本地文件读取附件字节

        Args:
            key: 文本结果

        Returns:
            处理结果
        """
        return self._path(key).read_bytes()

    def delete(self, key: str) -> None:
        """删除本地附件文件

        Args:
            key: 文本结果
        """
        self._path(key).unlink(missing_ok=True)


_storage: AttachmentStorage = LocalAttachmentStorage(ATTACHMENT_STORAGE_DIR)


def get_storage() -> AttachmentStorage:
    """返回当前附件存储实例

    Returns:
        处理结果
    """
    return _storage
