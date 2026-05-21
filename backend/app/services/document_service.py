import json
import logging
import re
import time
import unicodedata

import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

from app.config import (
    DEEPSEEK_BASE_URL,
    DEEPSEEK_MAX_INPUT_CHARS,
    DEEPSEEK_MODEL,
    DOC_LARGE_THRESHOLD_CHARS,
    LLM_RETRY_COUNT,
    MAX_LLM_INPUT_CHARS,
)
from app.prompts import JSON_ENTRIES_PROMPT, REFINE_PROMPTS
from app.utils.chunker import chunk_text

logger = logging.getLogger(__name__)

# ============================================================
# JSON parsing helpers (multi-strategy, shared by all paths)
# ============================================================


def _try_json_parse(text: str) -> list[dict] | None:
    """Attempt to parse text as JSON array of {title, content} objects.

    Returns None if parsing fails or no valid entries found.
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None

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
    """Parse LLM response into list of {title, content} dicts.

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


# ============================================================
# LLM call helpers
# ============================================================


_deepseek_client = None
_deepseek_client_key = None


def _get_deepseek_client(api_key: str):
    """Return a shared DeepSeek OpenAI client, recreating if API key changes."""
    global _deepseek_client, _deepseek_client_key
    if _deepseek_client is None or _deepseek_client_key != api_key:
        from openai import OpenAI

        _deepseek_client = OpenAI(api_key=api_key, base_url=DEEPSEEK_BASE_URL)
        _deepseek_client_key = api_key
    return _deepseek_client


def _call_ollama_for_refine(
    text: str, prompt: str, max_retries: int = LLM_RETRY_COUNT
) -> str:
    """Send full text to local Ollama LLM for refinement, with retry."""
    from app.services.llm_service import LLMService

    if len(text) > MAX_LLM_INPUT_CHARS:
        logger.warning(
            "Text exceeds LLM input limit (%d > %d chars), truncating",
            len(text),
            MAX_LLM_INPUT_CHARS,
        )
        text = text[:MAX_LLM_INPUT_CHARS] + "\n...(内容过长，已截断)"

    llm = LLMService.get_instance().llm
    messages = [
        {"role": "system", "content": prompt},
        {"role": "user", "content": text},
    ]

    last_error = None
    for attempt in range(max_retries + 1):
        try:
            response = llm.invoke(messages)
            result = response.content if hasattr(response, "content") else str(response)
            if not result or not result.strip():
                raise ValueError("LLM returned empty response")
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


def _call_deepseek_for_refine(
    text: str, prompt: str, api_key: str, max_retries: int = LLM_RETRY_COUNT
) -> str:
    """Send full text to DeepSeek API for refinement, with retry."""
    if len(text) > DEEPSEEK_MAX_INPUT_CHARS:
        logger.warning(
            "DeepSeek input exceeds %d chars (%d), truncating",
            DEEPSEEK_MAX_INPUT_CHARS,
            len(text),
        )
        text = text[:DEEPSEEK_MAX_INPUT_CHARS] + "\n...(文档过长，已截取末尾)"

    client = _get_deepseek_client(api_key)
    last_error = None
    for attempt in range(max_retries + 1):
        try:
            response = client.chat.completions.create(
                model=DEEPSEEK_MODEL,
                messages=[
                    {"role": "system", "content": prompt},
                    {"role": "user", "content": text},
                ],
                stream=False,
                temperature=0.1,
            )
            result = response.choices[0].message.content
            if not result or not result.strip():
                raise ValueError("DeepSeek returned empty response")
            return result
        except Exception as e:
            last_error = e
            logger.warning(
                "DeepSeek refine attempt %d/%d failed: %s",
                attempt + 1,
                max_retries + 1,
                e,
            )
            if attempt < max_retries:
                time.sleep(1)
    raise last_error  # type: ignore[misc]


def _call_deepseek_parse_to_entries(
    text: str, api_key: str, max_retries: int = LLM_RETRY_COUNT
) -> list[dict]:
    """Send text to DeepSeek and return parsed list of {title, content} dicts."""
    if len(text) > DEEPSEEK_MAX_INPUT_CHARS:
        logger.warning(
            "DeepSeek input exceeds %d chars (%d), truncating",
            DEEPSEEK_MAX_INPUT_CHARS,
            len(text),
        )
        text = text[:DEEPSEEK_MAX_INPUT_CHARS] + "\n...(文档过长，已截取末尾)"

    client = _get_deepseek_client(api_key)
    last_error = None
    for attempt in range(max_retries + 1):
        try:
            response = client.chat.completions.create(
                model=DEEPSEEK_MODEL,
                messages=[
                    {"role": "system", "content": JSON_ENTRIES_PROMPT},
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


def _parse_via_ollama(text: str, max_retries: int = LLM_RETRY_COUNT) -> list[dict]:
    """Send text to local Ollama LLM for structured JSON parsing, with retry."""
    from app.services.llm_service import LLMService

    if len(text) > MAX_LLM_INPUT_CHARS:
        text = text[:MAX_LLM_INPUT_CHARS] + "\n...(内容过长，已截断)"

    llm = LLMService.get_instance().llm
    messages = [
        {"role": "system", "content": JSON_ENTRIES_PROMPT},
        {"role": "user", "content": text},
    ]

    last_error = None
    for attempt in range(max_retries + 1):
        try:
            response = llm.invoke(messages)
            result = response.content if hasattr(response, "content") else str(response)
            if not result or not result.strip():
                raise ValueError("LLM returned empty response")

            entries = _parse_json_response(result)
            if not entries:
                raise ValueError("No valid entries after parsing LLM response")
            return entries

        except Exception as e:
            last_error = e
            logger.warning(
                "Ollama parse attempt %d/%d failed: %s", attempt + 1, max_retries + 1, e
            )
            if attempt < max_retries:
                time.sleep(1)
    raise last_error  # type: ignore[misc]


# ============================================================
# DocumentService
# ============================================================


class DocumentService:
    # ---- Text extraction ----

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

    # ---- Text cleaning (pre-AI) ----

    @staticmethod
    def clean_text(raw_text: str) -> str:
        """Clean extracted PDF text: normalize whitespace, remove artifacts.

        Runs BEFORE AI processing so the model receives clean input.
        """
        # 1. Remove control characters (keep newlines and tabs)
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", "", raw_text)

        # 2. Unicode normalization (fullwidth→halfwidth, compose/decompose)
        text = unicodedata.normalize("NFKC", text)

        # 3. Collapse 3+ consecutive newlines to 2
        text = re.sub(r"\n{3,}", "\n\n", text)

        # 4. Strip each line and remove noise lines
        lines = [line.strip() for line in text.split("\n")]
        cleaned: list[str] = []
        for line in lines:
            if not line:
                cleaned.append(line)
                continue
            # Standalone digits → page number
            if re.match(r"^\s*\d{1,4}\s*$", line):
                continue
            # Horizontal rules
            if re.match(r"^[-_=*─—]{4,}$", line):
                continue
            # "第 N 页" pattern
            if re.match(r"^\s*第\s*\d+\s*页", line):
                continue
            cleaned.append(line)

        text = "\n".join(cleaned)
        # Final pass: collapse multiple blank lines
        text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
        return text.strip()

    # ---- Document type detection ----

    @staticmethod
    def _detect_document_type(text: str) -> str:
        """Heuristic document type detection from text sample."""
        sample = text[:2000]
        if len(re.findall(r"[\n]?[Q问][：:\s]", sample)) >= 3:
            return "faq"
        if len(re.findall(r"第[一二三四五六七八九十\d]+[章节条]", sample)) >= 2:
            return "regulatory"
        return "default"

    # ---- AI refinement (unified, no chunking) ----

    @staticmethod
    def refine_document(
        raw_text: str, provider: str = "ollama", api_key: str = ""
    ) -> str:
        """Refine cleaned document with AI — full text in one pass, no chunking.

        For Ollama: if document exceeds the local model context, raises ValueError
        suggesting DeepSeek.
        """
        if not raw_text.strip():
            return raw_text

        if provider == "ollama" and len(raw_text) > DOC_LARGE_THRESHOLD_CHARS:
            raise ValueError(
                f"文档过大（{len(raw_text)}字符），超出本地模型处理能力。"
                f"建议使用 DeepSeek（设置 refine_provider=deepseek 并配置 API Key），"
                f"或缩减文档大小。"
            )

        doc_type = DocumentService._detect_document_type(raw_text)
        prompt = REFINE_PROMPTS.get(doc_type, REFINE_PROMPTS["default"])
        logger.info(
            "Refining document: %d chars, type=%s, provider=%s",
            len(raw_text),
            doc_type,
            provider,
        )

        if provider == "deepseek" and api_key:
            return _call_deepseek_for_refine(raw_text, prompt, api_key)
        else:
            return _call_ollama_for_refine(raw_text, prompt)

    # ---- Structured parsing (unified Ollama + DeepSeek) ----

    @staticmethod
    def parse_document_to_entries(
        refined_text: str, provider: str = "ollama", api_key: str = ""
    ) -> list[dict]:
        """Parse refined text into structured {title, content} entries.

        Both Ollama and DeepSeek use the same JSON-structured prompt.
        Returns list of {"title": str, "content": str} dicts.
        """
        if not refined_text.strip():
            logger.warning("parse_document_to_entries: empty text")
            return []

        if provider == "deepseek" and api_key:
            entries = _call_deepseek_parse_to_entries(refined_text, api_key)
        else:
            entries = _parse_via_ollama(refined_text)

        # Deduplicate
        before = len(entries)
        entries = _deduplicate_entries(entries)
        if len(entries) < before:
            logger.info("Removed %d duplicate entries", before - len(entries))

        logger.info("Parsed %d entries via %s", len(entries), provider)
        return entries

    # ---- Utility (kept for backward compat — old-format reindex) ----

    @staticmethod
    def chunk_document(
        text: str, chunk_size: int | None = None, chunk_overlap: int | None = None
    ) -> list[str]:
        return chunk_text(text, chunk_size, chunk_overlap)
