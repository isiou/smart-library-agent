"""本地 CrossEncoder 重排服务：为 RAG 检索结果做重排。

加载只在后台进行：模型是数 GB 的 HuggingFace 下载，任何在请求路径上同步加载的做法，
都会让一次冷启动、慢下载或坏下载无限期挂住所有并发 RAG 请求。因此：

  - 加载永远跑在工作线程上，请求本身不承担下载；
  - 请求对进行中的加载最多等 `RERANKER_WAIT_SECONDS`；
  - 连续失败由 `RERANKER_RETRY_COOLDOWN_SECONDS` 限流；
  - 模型就绪前，重排降级为按原顺序排序。

回归绊线：不要在检索或任何请求路径上内联加载模型，也不要配无界的 `Event.wait()`。
"""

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

# HF_HOME / HF_ENDPOINT 由 `app/config.py` 发布到环境变量，不在本模块设置。
# 回归绊线：这两个变量必须在 `huggingface_hub` 被导入之前设置好，因为它在自身 import
# 时读一次并固化进 `constants.HF_HUB_CACHE`，之后再设完全无效。本模块在 lifespan 里
# 导入，晚于 `import app.main` 的模块级导入链把 `huggingface_hub` 拉进来的时刻，
# 设在这里会让缓存冻结到不可写的 ~/.cache/huggingface，重排报 WinError 5，
# 而 RAG 静默降级为按分数排序。config.py 是任何代码最早导入的模块，
# 因此它是唯一安全的位置；完整说明见那里。


def resolve_reranker_device(configured: str, cuda_available: bool) -> str:
    """把配置解析成 CrossEncoder 的 device；CUDA 不可用时回退 CPU。"""
    if configured == "cpu":
        return "cpu"
    return "cuda" if cuda_available else "cpu"


def _cuda_available() -> bool:
    """惰性探测 CUDA；torch 缺失或驱动异常都按 CPU 处理。"""
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:
        return False


def _model_device(model) -> str:
    """读取实际加载设备，只用于日志。"""
    try:
        return str(model.model.device)
    except Exception:
        return "unknown"


class RerankerService:
    _model = None
    _loading = False
    _ready = threading.Event()  # 每次加载尝试结束（成功或失败）都会 set
    _lock = threading.Lock()
    _last_attempt = 0.0
    _load_error: str | None = None

    # 加载

    @classmethod
    def _load_model(cls) -> None:
        """加载模型：写入 `cls._model` 或抛异常。

        纯加载器，生命周期标志由 `_load_worker` 处理，因此测试可以替换它而
        不破坏服务的状态机。
        """
        from sentence_transformers import CrossEncoder

        cuda_available = False if RERANKER_DEVICE == "cpu" else _cuda_available()
        device = resolve_reranker_device(RERANKER_DEVICE, cuda_available)
        if RERANKER_DEVICE == "cuda" and device == "cpu":
            logger.warning("RERANKER_DEVICE=cuda requested but CUDA is unavailable; using CPU")
        try:
            cls._model = CrossEncoder(RERANKER_MODEL, device=device)
        except Exception:
            if device != "cuda":
                raise
            # 显卡驱动、显存不足或 CUDA wheel 不匹配都可能让加载失败；
            # 回退 CPU 比让整条 RAG 持续降级更可控。
            logger.exception("Reranker failed to load on CUDA; retrying on CPU")
            cls._model = CrossEncoder(RERANKER_MODEL, device="cpu")

    @classmethod
    def _load_worker(cls) -> None:
        """线程主体。无论如何都会清掉 `_loading` 并 set `_ready`。"""
        try:
            cls._load_model()
        except Exception as e:
            cls._load_error = str(e)
            cls._model = None
            logger.warning(
                "Failed to load reranker model %s (%s). RAG will use simple score "
                "ordering until it loads; verify access to %s or run pull_models.py.",
                RERANKER_MODEL,
                e,
                HF_ENDPOINT or "the HuggingFace endpoint",
            )
        else:
            cls._load_error = None
            logger.info(
                "Reranker model loaded: %s on %s",
                RERANKER_MODEL,
                _model_device(cls._model),
            )
        finally:
            with cls._lock:
                cls._loading = False
            cls._ready.set()

    @classmethod
    def _start_load(cls, wait_seconds: float = 0.0) -> bool:
        """确保加载在进行中，短暂等待后报告是否就绪。

        只有模型真的可用才返回 True。
        """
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
            # 有界等待：卡住的下载不能把请求一直钉在这里。
            event.wait(timeout=wait_seconds)

        return cls._model is not None

    @classmethod
    def warm_up_async(cls) -> None:
        """在后台发起加载且不阻塞（应用启动时调用）。"""
        cls._start_load(wait_seconds=0.0)

    @classmethod
    def load_blocking(cls, timeout: float | None = None) -> bool:
        """加载并等待完成 —— 供安装脚本使用，绝不要放在请求路径上。

        冷下载是数 GB 级的，所以默认一直等到结束（HuggingFace 客户端会自己打印进度）。
        """
        if cls._start_load(wait_seconds=0.0):
            return True
        cls._ready.wait(timeout=timeout)
        return cls._model is not None

    @classmethod
    def is_ready(cls) -> bool:
        return cls._model is not None

    # 推理

    @classmethod
    def rerank_with_indices(
        cls, query: str, documents: list[str], top_k: int = RAG_RERANK_TOP_K
    ) -> list[tuple[str, float, int]]:
        """重排文档，返回 `(doc, score, original_index)` 元组。

        `original_index` 让调用方把重排后的文档映射回它的 metadata。模型不可用时
        退回递减的合成分数，保证检索永远有结果返回。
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
    """重排不可用时的降级排序：保持向量检索顺序，给出递减的合成相关度。

    两种情况下走这里：配置关闭了重排（`RAG_RERANK_ENABLED=0`），或模型尚未加载
    / 加载失败 / 预测抛异常。合成分数只用于前端排序展示（1.0、0.9、0.8 …），
    不代表任何模型置信度；调用方不要把它当作可比较的相似度。
    """
    return [(doc, 1.0 - i * 0.1, i) for i, doc in enumerate(documents[:top_k])]
