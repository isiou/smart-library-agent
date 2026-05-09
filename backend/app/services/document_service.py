import json
import logging
import re
import time

import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

from app.config import (
    DEEPSEEK_BASE_URL,
    DEEPSEEK_CHUNK_OVERLAP,
    DEEPSEEK_CHUNK_SIZE,
    DEEPSEEK_MAX_INPUT_CHARS,
    DEEPSEEK_MODEL,
    MAX_LLM_INPUT_CHARS,
    REFINE_CHUNK_OVERLAP,
    REFINE_CHUNK_SIZE,
)
from app.prompts import DEEPSEEK_JSON_PROMPT, REFINE_PROMPT
from app.utils.chunker import chunk_text

logger = logging.getLogger(__name__)


def _try_json_parse(text: str) -> list[dict] | None:
    """Attempt to parse text as JSON array of {title, content} objects.

    Returns None if parsing fails or no valid entries found.
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None

    # Accept a single dict (wrap into list) or an array
    if isinstance(data, dict) and "title" in data and "content" in data:
        data = [data]
    if not isinstance(data, list):
        return None

    validated: list[dict] = []
    for i, item in enumerate(data):
        if not isinstance(item, dict):
            logger.warning("JSON entry %d is not a dict, skipping", i)
            continue
        title = (item.get("title") or "").strip()
        content = (item.get("content") or "").strip()
        if not title or not content:
            logger.warning("JSON entry %d missing title or content, skipping", i)
            continue
        validated.append({"title": title, "content": content})

    if not validated:
        return None
    return validated


def _fallback_split_entries(text: str) -> list[dict]:
    """Last-resort: split by '---', use first line of each part as title."""
    parts = [p.strip() for p in text.split("---") if p.strip()]
    entries: list[dict] = []
    for i, part in enumerate(parts):
        lines = part.split("\n", 1)
        title = lines[0].strip()[:80]
        content = lines[1].strip() if len(lines) > 1 else part
        if title or content:
            entries.append(
                {"title": title or f"条目{i + 1}", "content": content or title}
            )
    return entries


def _parse_json_response(response_text: str) -> list[dict]:
    """Parse DeepSeek response into list of {title, content} dicts.

    Uses four strategies in descending order of preference.
    """
    text = response_text.strip()
    if not text:
        return []

    # Strategy 1: Direct json.loads()
    result = _try_json_parse(text)
    if result:
        return result

    # Strategy 2: Extract from markdown code block ```json ... ``` or ``` ... ```
    m = re.search(r"```(?:json)?\s*\n?(\[[\s\S]*?\])\s*\n?```", text)
    if m:
        result = _try_json_parse(m.group(1).strip())
        if result:
            return result

    # Strategy 3: Regex find JSON array anywhere in the text
    m = re.search(r"(\[\s*\{[\s\S]*\}\s*\])", text)
    if m:
        result = _try_json_parse(m.group(1))
        if result:
            return result

    # Strategy 4: Fallback — split by "---"
    logger.warning("All JSON parsing strategies failed, using --- fallback")
    return _fallback_split_entries(text)


def _deduplicate_entries(entries: list[dict]) -> list[dict]:
    """Remove near-duplicate entries by first 30 chars of title."""
    seen: set[str] = set()
    result: list[dict] = []
    for entry in entries:
        fp = entry["title"][:30].strip()
        if fp not in seen:
            seen.add(fp)
            result.append(entry)
    return result


def _call_deepseek_parse_to_entries(
    text: str, api_key: str, max_retries: int = 2
) -> list[dict]:
    """Send text to DeepSeek and return parsed list of {title, content} dicts."""
    from openai import OpenAI

    if len(text) > DEEPSEEK_MAX_INPUT_CHARS:
        logger.warning(
            "DeepSeek input exceeds %d chars (%d), truncating",
            DEEPSEEK_MAX_INPUT_CHARS,
            len(text),
        )
        text = text[:DEEPSEEK_MAX_INPUT_CHARS] + "\n...(文档过长，已截取末尾)"

    client = OpenAI(api_key=api_key, base_url=DEEPSEEK_BASE_URL)
    try:
        last_error = None
        for attempt in range(max_retries + 1):
            try:
                response = client.chat.completions.create(
                    model=DEEPSEEK_MODEL,
                    messages=[
                        {"role": "system", "content": DEEPSEEK_JSON_PROMPT},
                        {"role": "user", "content": text},
                    ],
                    stream=False,
                    temperature=0.1,
                )
                result = response.choices[0].message.content
                if not result or not result.strip():
                    raise ValueError("DeepSeek returned empty response")

                entries = _parse_json_response(result)
                if not entries:
                    raise ValueError("No valid entries after parsing DeepSeek response")
                return entries

            except Exception as e:
                last_error = e
                logger.warning(
                    "DeepSeek parse attempt %d/%d failed: %s",
                    attempt + 1,
                    max_retries + 1,
                    e,
                )
                if attempt < max_retries:
                    time.sleep(1)
        raise last_error  # type: ignore[misc]
    finally:
        client.close()


def _call_llm_refine(text: str, max_retries: int = 2) -> str:
    """Call LLM to refine a single text chunk, with retry on failure."""
    from app.services.llm_service import LLMService

    # Trim if exceeds safety threshold
    if len(text) > MAX_LLM_INPUT_CHARS:
        text = text[:MAX_LLM_INPUT_CHARS] + "\n...(内容过长，已截断)"

    llm = LLMService.get_instance().llm
    messages = [
        {"role": "system", "content": REFINE_PROMPT},
        {"role": "user", "content": text},
    ]

    last_error = None
    for attempt in range(max_retries + 1):
        try:
            response = llm.invoke(messages)
            result = response.content if hasattr(response, "content") else str(response)
            if not result or not result.strip():
                raise ValueError("LLM returned empty response")
            # If result is suspiciously short (<30% of input), it may be truncated
            if len(result) < len(text) * 0.3 and len(text) > 500:
                logger.warning(
                    "LLM refine result unusually short (%d chars vs %d input)",
                    len(result),
                    len(text),
                )
            return result
        except Exception as e:
            last_error = e
            logger.warning(
                "LLM refine attempt %d/%d failed: %s", attempt + 1, max_retries + 1, e
            )
            if attempt < max_retries:
                time.sleep(1)
    raise last_error  # type: ignore[misc]


def _deduplicate_paragraphs(paragraphs: list[str]) -> list[str]:
    """Remove near-duplicate paragraphs using prefix fingerprinting."""
    seen: set[str] = set()
    result: list[str] = []
    for p in paragraphs:
        p = p.strip()
        if not p:
            continue
        fp = p[:60].strip()
        if fp not in seen:
            seen.add(fp)
            result.append(p)
    return result


class DocumentService:
    @staticmethod
    def extract_text_from_pdf(file_path: str) -> str:
        reader = PdfReader(file_path)
        text_parts = []
        for page in reader.pages:
            page_text = page.extract_text()
            if page_text:
                text_parts.append(page_text)
        return "\n\n".join(text_parts)

    @staticmethod
    def scrape_wechat_url(url: str) -> str:
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        }
        try:
            with requests.get(url, headers=headers, timeout=(10, 30)) as resp:
                resp.raise_for_status()
                resp.encoding = "utf-8"
                html_text = resp.text
        except requests.RequestException as e:
            raise ValueError(f"无法访问公众号文章: {e!s}") from e

        soup = BeautifulSoup(html_text, "lxml")

        content_elem = soup.find("div", id="js_content")
        if content_elem:
            return content_elem.get_text(separator="\n")

        meta = soup.find("meta", property="og:title")
        title = meta.get("content") if meta else ""
        for script in soup(["script", "style"]):
            script.decompose()
        text = soup.get_text(separator="\n")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return title + "\n" + "\n".join(lines) if title else "\n".join(lines)

    @staticmethod
    def refine_document(
        raw_text: str, provider: str = "ollama", api_key: str = ""
    ) -> str:
        """Pre-split large text, refine each chunk via local LLM, merge with dedup.

        Note: For DeepSeek, use parse_document_to_entries() instead.
        """
        # 1. Coarse pre-split into large chunks
        chunks = chunk_text(raw_text, REFINE_CHUNK_SIZE, REFINE_CHUNK_OVERLAP)
        logger.info(
            "Refining document: %d pre-chunks from %d chars", len(chunks), len(raw_text)
        )

        # 2. Refine each chunk independently (always Ollama)
        all_paragraphs: list[str] = []
        for i, chunk in enumerate(chunks):
            try:
                refined = _call_llm_refine(chunk)
                paras = [p.strip() for p in refined.split("---") if p.strip()]
                all_paragraphs.extend(paras)
                logger.info(
                    "Chunk %d/%d refined: %d paragraphs", i + 1, len(chunks), len(paras)
                )
            except Exception:
                logger.warning(
                    "Chunk %d/%d refine failed, keeping raw", i + 1, len(chunks)
                )
                all_paragraphs.append(chunk)

        # 3. Deduplicate (overlapping chunks produce near-identical paragraphs)
        merged = _deduplicate_paragraphs(all_paragraphs)
        logger.info(
            "Refine complete: %d paragraphs after dedup (from %d raw)",
            len(merged),
            len(all_paragraphs),
        )
        return "\n---\n".join(merged)

    @staticmethod
    def parse_document_to_entries(raw_text: str, api_key: str) -> list[dict]:
        """Parse full document into knowledge entries via DeepSeek JSON API.

        For small documents sends the entire text in one call.
        For large documents splits into overlapping chunks, processes each,
        then merges and deduplicates the JSON arrays.

        Returns list of {"title": str, "content": str} dicts.
        """
        if not raw_text.strip():
            logger.warning("parse_document_to_entries: empty text")
            return []

        if len(raw_text) <= DEEPSEEK_CHUNK_SIZE:
            entries = _call_deepseek_parse_to_entries(raw_text, api_key)
            logger.info("DeepSeek parsed %d entries in single call", len(entries))
            return entries

        # Large document: split into overlapping chunks
        chunks = chunk_text(raw_text, DEEPSEEK_CHUNK_SIZE, DEEPSEEK_CHUNK_OVERLAP)
        logger.info(
            "Large document (%d chars): split into %d chunks for DeepSeek",
            len(raw_text),
            len(chunks),
        )

        all_entries: list[dict] = []
        for i, chunk in enumerate(chunks):
            try:
                entries = _call_deepseek_parse_to_entries(chunk, api_key)
                all_entries.extend(entries)
                logger.info(
                    "DeepSeek chunk %d/%d: %d entries", i + 1, len(chunks), len(entries)
                )
            except Exception:
                logger.warning(
                    "DeepSeek chunk %d/%d failed, skipping", i + 1, len(chunks)
                )

        # Deduplicate entries across overlapping chunk boundaries
        before = len(all_entries)
        all_entries = _deduplicate_entries(all_entries)
        if len(all_entries) < before:
            logger.info(
                "Removed %d duplicate entries after merge", before - len(all_entries)
            )

        logger.info(
            "DeepSeek total: %d entries from %d chunks", len(all_entries), len(chunks)
        )
        return all_entries

    @staticmethod
    def chunk_document(
        text: str, chunk_size: int | None = None, chunk_overlap: int | None = None
    ) -> list[str]:
        return chunk_text(text, chunk_size, chunk_overlap)
