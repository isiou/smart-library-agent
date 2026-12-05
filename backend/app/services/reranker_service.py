"""本地 CrossEncoder 检索结果重排服务"""

from __future__ import annotations

import logging
import threading
import time

from app.config import (
    HF_ENDPOINT,
    RAG_RERANK_TOP_K,
    RERANKER_DEVICE,
    RERANKER_MODEL,
    RERANKER_RETRY_COOLDOWN_SECONDS,
    RERANKER_WAIT_SECONDS,
)


logger = logging.getLogger(__name__)


def resolve_reranker_device(configured: str, cuda_available: bool) -> str:
    """将配置解析为模型运行设备

    Args:
        configured: 文本结果
        cuda_available: 布尔结果

    Returns:
        文本结果
    """
    if configured == "cpu":
        return "cpu"
    return "cuda" if cuda_available else "cpu"


def _cuda_available() -> bool:
    """探测 CUDA 可用性"""
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:
        return False


def _model_device(model) -> str:
    """读取模型实际加载设备"""
    try:
        return str(model.model.device)
    except Exception:
        return "unknown"


class RerankerService:
    """重排模型后台加载与推理入口"""

    _model = None
    _loading = False
    _ready = threading.Event()  # 每次加载尝试结束时通知等待方
    _lock = threading.Lock()
    _last_attempt = 0.0
    _load_error: str | None = None

    # 加载

    @classmethod
    def _load_model(cls) -> None:
        """加载模型到内存"""
        from sentence_transformers import CrossEncoder

        cuda_available = False if RERANKER_DEVICE == "cpu" else _cuda_available()
        device = resolve_reranker_device(RERANKER_DEVICE, cuda_available)
        if RERANKER_DEVICE == "cuda" and device == "cpu":
            logger.warning("配置 RERANKER_DEVICE=cuda 但 CUDA 不可用，改用 CPU")
        try:
            cls._model = CrossEncoder(RERANKER_MODEL, device=device)
        except Exception:
            if device != "cuda":
                raise
            # CUDA 加载失败时回退 CPU
            logger.exception("Reranker failed to load on CUDA; retrying on CPU")
            cls._model = CrossEncoder(RERANKER_MODEL, device="cpu")

    @classmethod
    def _load_worker(cls) -> None:
        """后台加载线程主体"""
        try:
            cls._load_model()
        except Exception as e:
            cls._load_error = str(e)
            cls._model = None
            logger.warning(
                "重排模型 %s 加载失败（%s），加载成功前 RAG 将按分数排序；请检查 %s 访问或执行 pull_models.py"
                "ordering until it loads; verify access to %s or run pull_models.py.",
                RERANKER_MODEL,
                e,
                HF_ENDPOINT or "the HuggingFace endpoint",
            )
        else:
            cls._load_error = None
            logger.info(
                "重排模型 %s 已加载至 %s",
                RERANKER_MODEL,
                _model_device(cls._model),
            )
        finally:
            with cls._lock:
                cls._loading = False
            cls._ready.set()

    @classmethod
    def _start_load(cls, wait_seconds: float = 0.0) -> bool:
        """等待加载完成并报告模型可用性"""
        if cls._model is not None:
            return True

        event = cls._ready
        with cls._lock:
            if cls._model is not None:
                return True
            due = time.monotonic() - cls._last_attempt >= RERANKER_RETRY_COOLDOWN_SECONDS
            if not cls._loading and due:
                cls._loading = True
                cls._last_attempt = time.monotonic()
                cls._ready.clear()
                event = cls._ready
                threading.Thread(target=cls._load_worker, name="reranker-load", daemon=True).start()

        if wait_seconds > 0 and not event.is_set():
            # 有界等待以避免请求长期挂起
            event.wait(timeout=wait_seconds)

        return cls._model is not None

    @classmethod
    def warm_up_async(cls) -> None:
        """后台发起模型加载"""
        cls._start_load(wait_seconds=0.0)

    @classmethod
    def load_blocking(cls, timeout: float | None = None) -> bool:
        """同步加载模型供安装脚本使用

        Args:
            timeout: 参数值

        Returns:
            布尔结果
        """
        if cls._start_load(wait_seconds=0.0):
            return True
        cls._ready.wait(timeout=timeout)
        return cls._model is not None

    @classmethod
    def is_ready(cls) -> bool:
        """判断模型是否已加载

        Returns:
            布尔结果
        """
        return cls._model is not None

    # 推理

    @classmethod
    def rerank_with_indices(
        cls, query: str, documents: list[str], top_k: int = RAG_RERANK_TOP_K
    ) -> list[tuple[str, float, int]]:
        """对文档重排

        Args:
            query: 检索词
            documents: 文档列表
            top_k: 返回条数

        Returns:
            文档、分数与原索引元组列表
        """
        cls._start_load(wait_seconds=RERANKER_WAIT_SECONDS)

        if cls._model is None:
            return degrade_by_original_order(documents, top_k)

        try:
            scores = cls._model.predict([[query, doc] for doc in documents])
        except Exception:
            logger.exception("Reranker prediction failed; falling back to score ordering")
            return degrade_by_original_order(documents, top_k)

        values = scores.tolist() if hasattr(scores, "tolist") else list(scores)
        scored = list(zip(documents, values, range(len(documents)), strict=True))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:top_k]


def degrade_by_original_order(documents: list[str], top_k: int) -> list[tuple[str, float, int]]:
    """模型不可用时的降级排序

    Returns:
        文档、分数与原索引元组列表

    Args:
        documents: 参数值
        top_k: 整数结果
    """
    return [(doc, 1.0 - i * 0.1, i) for i, doc in enumerate(documents[:top_k])]
