"""
Pull required models for the AI Library system.

Ollama models are pulled via `ollama pull`.
Reranker model is downloaded from HuggingFace (mirror via HF_ENDPOINT).

The embedding model is always needed (embeddings stay local). The chat model is
only needed when LLM_PROVIDER=ollama.

Usage:
    python pull_models.py                 # embedding + reranker
    python pull_models.py --all-models    # also the local chat model
    python pull_models.py --reranker-only # just the reranker
"""

import argparse
import subprocess
import sys

from app.config import (
    CHAT_MODEL,
    EMBEDDING_MODEL,
    HF_ENDPOINT,
    LLM_PROVIDER,
    RERANKER_MODEL,
)


def pull_ollama(model: str) -> bool:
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
        # The `ollama` CLI is not installed/on PATH. Previously this crashed the
        # whole script with an unhandled traceback before the reranker step.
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
    """Download/load the reranker via RerankerService.

    That service owns the HF_ENDPOINT / HF_HOME handling, so the download behaves
    identically here and at application startup.
    """
    where = HF_ENDPOINT or "huggingface.co (default)"
    print(f"  Downloading {RERANKER_MODEL} from {where} ...", end=" ", flush=True)
    from app.services.reranker_service import RerankerService

    if RerankerService.load_blocking():
        print("OK")
        return True
    print("FAILED")
    return False


def main() -> None:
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

    # The embedding model is always required — embeddings stay local regardless of
    # which chat provider is configured. The chat model is only needed when the
    # local provider is selected.
    ollama_models = [EMBEDDING_MODEL]
    if args.reranker_only:
        ollama_models = []
    elif LLM_PROVIDER == "ollama" or args.all_models:
        ollama_models = [CHAT_MODEL, EMBEDDING_MODEL]

    targets = [f"[Ollama]\t{m}" for m in ollama_models] + [f"[HF]\t{RERANKER_MODEL}"]

    print(f"Models to pull ({len(targets)}):")
    for m in targets:
        print(f"  - {m}")
    if not args.reranker_only and LLM_PROVIDER != "ollama" and not args.all_models:
        print(
            f"\n  Note: LLM_PROVIDER={LLM_PROVIDER}, so the local chat model "
            f"({CHAT_MODEL}) is not needed. Use --all-models to pull it anyway."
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
