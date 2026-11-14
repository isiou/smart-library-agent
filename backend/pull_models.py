"""拉取系统运行所需的 Ollama 与 HuggingFace 模型。"""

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
    """拉取一个 Ollama 模型，失败时把原因打到 stderr；返回值表示是否就绪。"""
    print(f"  Pulling {model} ...", end=" ", flush=True)
    try:
        result = subprocess.run(
            ["ollama", "pull", model],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except FileNotFoundError:
        print("FAILED")
        print(
            "    `ollama` CLI not found on PATH. Install Ollama "
            "(https://ollama.com/download) or set LLM_PROVIDER=deepseek and "
            "skip the local models.",
            file=sys.stderr,
        )
        return False
    except OSError as e:
        print("FAILED")
        print(f"    {e}", file=sys.stderr)
        return False

    if result.returncode == 0:
        print("OK")
        return True
    print("FAILED")
    for line in result.stderr.strip().splitlines():
        print(f"    {line}", file=sys.stderr)
    return False


def ensure_reranker() -> bool:
    """通过 `RerankerService` 下载/加载重排模型，返回值表示是否就绪。"""
    where = HF_ENDPOINT or "huggingface.co (default)"
    print(f"  Downloading {RERANKER_MODEL} from {where} ...", end=" ", flush=True)
    from app.services.reranker_service import RerankerService

    if RerankerService.load_blocking():
        print("OK")
        return True
    print("FAILED")
    return False


def main() -> None:
    """按命令行参数与 `LLM_PROVIDER` 配置拉取模型。"""
    parser = argparse.ArgumentParser(description="Pull the models this app needs.")
    parser.add_argument(
        "--all-models",
        action="store_true",
        help="Also pull the local chat model even when LLM_PROVIDER=deepseek.",
    )
    parser.add_argument(
        "--reranker-only",
        action="store_true",
        help="Only download the reranker (skip every Ollama model).",
    )
    args = parser.parse_args()

    ollama_models = [EMBEDDING_MODEL]
    if args.reranker_only:
        ollama_models = []
    elif LLM_PROVIDER == "ollama" or args.all_models:
        ollama_models = [OLLAMA_CHAT_MODEL, EMBEDDING_MODEL]

    targets = [f"[Ollama]\t{m}" for m in ollama_models] + [f"[HF]\t{RERANKER_MODEL}"]

    print(f"Models to pull ({len(targets)}):")
    for m in targets:
        print(f"  - {m}")
    if not args.reranker_only and LLM_PROVIDER != "ollama" and not args.all_models:
        print(
            f"\n  Note: LLM_PROVIDER={LLM_PROVIDER}, so the local chat model "
            f"({OLLAMA_CHAT_MODEL}) is not needed. Use --all-models to pull it anyway."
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
    print(f"\n{ok}/{len(targets)} models ready.")
    if failed:
        print("Failed:", file=sys.stderr)
        for name in failed:
            print(f"  - {name}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
