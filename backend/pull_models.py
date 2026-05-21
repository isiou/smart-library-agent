"""
Pull required models for the AI Library system.

Ollama models are pulled via `ollama pull`.
Reranker model is downloaded from HuggingFace (mirror via HF_ENDPOINT).

Usage:
    python pull_models.py
"""

import os
import subprocess
import sys

from app.config import CHAT_MODEL, EMBEDDING_MODEL, RERANKER_MODEL, HF_ENDPOINT


def pull_ollama(model: str) -> bool:
    print(f"  Pulling {model} ...", end=" ", flush=True)
    result = subprocess.run(
        ["ollama", "pull", model],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode == 0:
        print("OK")
        return True
    print("FAILED")
    for line in result.stderr.strip().splitlines():
        print(f"    {line}", file=sys.stderr)
    return False


def ensure_reranker() -> bool:
    os.environ.setdefault("HF_ENDPOINT", HF_ENDPOINT)
    print(f"  Downloading {RERANKER_MODEL} ...", end=" ", flush=True)
    try:
        from sentence_transformers import CrossEncoder

        _ = CrossEncoder(RERANKER_MODEL)
        print("OK")
    except Exception as e:
        print("FAILED")
        print(f"    {e}", file=sys.stderr)
        return False
    return True


def main():
    ollama_models = [CHAT_MODEL, EMBEDDING_MODEL]
    all_models = [f"[Ollama]\t{m}" for m in ollama_models] + [f"[HF]\t{RERANKER_MODEL}"]

    print(f"Models to pull ({len(all_models)}):")
    for m in all_models:
        print(f"  - {m}")
    print()

    failed: list[str] = []

    for model in ollama_models:
        if not pull_ollama(model):
            failed.append(f"[Ollama]\t{model}")

    print()
    if not ensure_reranker():
        failed.append(f"[HF]\t{RERANKER_MODEL}")

    ok = len(all_models) - len(failed)
    print(f"\n{ok}/{len(all_models)} models ready.")
    if failed:
        print("Failed:", file=sys.stderr)
        for f in failed:
            print(f"  - {f}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
