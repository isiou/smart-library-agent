"""拉取运行所需的 Ollama 与 HuggingFace 模型"""

import argparse
import subprocess
import sys

from app.config import (
    EMBEDDING_MODEL,
    HF_ENDPOINT,
    LLM_PROVIDER,
    OLLAMA_CHAT_MODEL,
    RERANKER_MODEL,
)


def pull_ollama(model: str) -> bool:
    """拉取单个 Ollama 模型并返回就绪状态

    Args:
        model: 文本结果

    Returns:
        布尔结果
    """
    print(f"  拉取 {model} ...", end=" ", flush=True)
    try:
        result = subprocess.run(
            ["ollama", "pull", model],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        print("失败")
        print(
            "未在 PATH 中找到 ollama 命令，请安装 Ollama(https://ollama.com/download) 或设置 LLM_PROVIDER=deepseek 跳过本地模型",
            file=sys.stderr,
        )
        return False
    except OSError as e:
        print("失败")
        print(f"    {e}", file=sys.stderr)
        return False

    if result.returncode == 0:
        print("完成")
        return True
    print("失败")
    for line in result.stderr.strip().splitlines():
        print(f"    {line}", file=sys.stderr)
    return False


def ensure_reranker() -> bool:
    """加载重排模型并返回就绪状态

    Returns:
        布尔结果
    """
    where = HF_ENDPOINT or "huggingface.co (default)"
    print(f"  从 {where} 下载 {RERANKER_MODEL} ...", end=" ", flush=True)
    from app.services.reranker_service import RerankerService

    if RerankerService.load_blocking():
        print("完成")
        return True
    print("失败")
    return False


def main() -> None:
    """按命令行参数与模型配置拉取所需模型"""
    parser = argparse.ArgumentParser(description="拉取运行所需模型")
    parser.add_argument(
        "--all-models",
        action="store_true",
        help="即使 LLM_PROVIDER=deepseek 也拉取本地对话模型",
    )
    parser.add_argument(
        "--reranker-only",
        action="store_true",
        help="仅下载重排模型，跳过所有 Ollama 模型",
    )
    args = parser.parse_args()

    ollama_models = [EMBEDDING_MODEL]
    if args.reranker_only:
        ollama_models = []
    elif LLM_PROVIDER == "ollama" or args.all_models:
        ollama_models = [OLLAMA_CHAT_MODEL, EMBEDDING_MODEL]

    targets = [f"[Ollama]\t{m}" for m in ollama_models] + [f"[HF]\t{RERANKER_MODEL}"]

    print(f"待拉取模型（{len(targets)} 个）:")
    for m in targets:
        print(f"  - {m}")
    if not args.reranker_only and LLM_PROVIDER != "ollama" and not args.all_models:
        print(
            f"当前 LLM_PROVIDER={LLM_PROVIDER}，无需本地对话模型 {OLLAMA_CHAT_MODEL}；如需拉取请使用 --all-models"
        )
    print()

    failed: list[str] = []

    for model in ollama_models:
        if not pull_ollama(model):
            failed.append(f"[Ollama]\t{model}")

    if not args.reranker_only:
        print()
    if not ensure_reranker():
        failed.append(f"[HF]\t{RERANKER_MODEL}")

    ok = len(targets) - len(failed)
    print(f"\n{ok}/{len(targets)} 个模型就绪")
    if failed:
        print("失败项:", file=sys.stderr)
        for name in failed:
            print(f"  - {name}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
