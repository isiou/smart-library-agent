"""Document ingestion: PDF/WeChat extraction, cleaning, AI refinement, entry parsing.

Two LLM providers are supported, selected by ``REFINE_PROVIDER``:

* ``deepseek`` (default) — DeepSeek API via the OpenAI SDK. Large context, better
  quality, no local-model size ceiling.
* ``ollama`` — the local chat model. Free but capped at ``MAX_LLM_INPUT_CHARS``.

The API key is read from ``DEEPSEEK_API_KEY``; it is never passed in per request.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import re
import socket
import time
import unicodedata
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader

from app.config import (
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    DEEPSEEK_MAX_INPUT_CHARS,
    DEEPSEEK_MODEL,
    DOC_LARGE_THRESHOLD_CHARS,
    LLM_RETRY_COUNT,
    MAX_LLM_INPUT_CHARS,
    REFINE_PROVIDER,
)
from app.prompts import (
    ACTIVITY_REFINE_PROMPT,
    JSON_ENTRIES_PROMPT,
    REFINE_PROMPTS,
)
from app.utils.chunker import chunk_text


logger = logging.getLogger(__name__)


# ============================================================
# JSON parsing helpers (multi-strategy)
# ============================================================


def _try_json_parse(text: str) -> list[dict] | None:
    """Parse text as a JSON array of {title, content} objects.

    Returns None if parsing fails or no valid entries were found.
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

    return validated or None


def _fallback_split_entries(text: str) -> list[dict]:
    """Last resort: split on '---' and use each part's first line as its title."""
    entries: list[dict] = []
    for i, part in enumerate(p.strip() for p in text.split("---") if p.strip()):
        lines = part.split("\n", 1)
        title = lines[0].strip()[:80]
        content = lines[1].strip() if len(lines) > 1 else part
        if title or content:
            entries.append({"title": title or f"条目{i + 1}", "content": content or title})
    return entries


def _parse_activity_response(raw: str) -> dict | None:
    """Parse the activity-refinement JSON, tolerating fences and surrounding prose.

    Returns ``None`` (not ``{}``) so the caller can distinguish "the model answered
    badly" from "the model answered with empty fields" — the first means keep the raw
    text, the second is a legitimate outcome (nothing was found in the article).

    注意 `_FENCE_RE` 定义在 `special_collection_service` 里，本模块没有那个常量，
    所以这里自己剥围栏 —— 不要跨模块引用一个私有名。
    """
    text = (raw or "").strip()
    if not text:
        return None
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _parse_json_response(response_text: str) -> list[dict]:
    """Parse an LLM response into a list of {title, content} dicts.

    Tries four strategies in descending order of preference.
    """
    text = response_text.strip()
    if not text:
        return []

    result = _try_json_parse(text)
    if result:
        return result

    m = re.search(r"```(?:json)?\s*\n?(\[[\s\S]*?\])\s*\n?```", text)
    if m:
        result = _try_json_parse(m.group(1).strip())
        if result:
            return result

    m = re.search(r"(\[\s*\{[\s\S]*\}\s*\])", text)
    if m:
        result = _try_json_parse(m.group(1))
        if result:
            return result

    logger.warning("All JSON parsing strategies failed, using --- fallback")
    return _fallback_split_entries(text)


def _deduplicate_entries(entries: list[dict]) -> list[dict]:
    """Drop near-duplicate entries by the first 30 characters of the title."""
    seen: set[str] = set()
    result: list[dict] = []
    for entry in entries:
        fingerprint = entry["title"][:30].strip()
        if fingerprint not in seen:
            seen.add(fingerprint)
            result.append(entry)
    return result


def _deduplicate_paragraphs(paragraphs: list[str]) -> list[str]:
    """Drop near-duplicate paragraphs by prefix fingerprint."""
    seen: set[str] = set()
    result: list[str] = []
    for paragraph in paragraphs:
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        fingerprint = paragraph[:60].strip()
        if fingerprint not in seen:
            seen.add(fingerprint)
            result.append(paragraph)
    return result


# ============================================================
# Unified LLM call path
# ============================================================


def normalize_refine_provider(provider: str | None) -> str:
    """Coerce a caller-supplied provider name to a supported value.

    The upload form used to accept any string: a typo like ``DeepSeek`` (or
    ``gpt``) fell through to the local branch, which then applied the 6000-char
    local ceiling instead of 100000 and silently truncated the document. Anything
    unrecognised now raises instead of silently changing behaviour.
    """
    value = (provider or "").strip().lower()
    if not value:
        return REFINE_PROVIDER
    if value not in ("deepseek", "ollama"):
        raise ValueError(f"refine_provider={provider!r} is not supported; expected 'deepseek' or 'ollama'")
    return value


def _char_limit(provider: str) -> int:
    """Input ceiling for the given provider."""
    return DEEPSEEK_MAX_INPUT_CHARS if provider == "deepseek" else MAX_LLM_INPUT_CHARS


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    logger.warning("Input exceeds %d chars (%d), truncating", limit, len(text))
    return text[:limit] + "\n...(内容过长，已截断)"


_deepseek_client = None


def _get_deepseek_client():
    """Return the shared DeepSeek OpenAI client."""
    global _deepseek_client
    if _deepseek_client is None:
        from openai import OpenAI

        _deepseek_client = OpenAI(api_key=DEEPSEEK_API_KEY, base_url=DEEPSEEK_BASE_URL)
    return _deepseek_client


def _invoke_deepseek(prompt: str, text: str, *, temperature: float = 0.1) -> str:
    response = _get_deepseek_client().chat.completions.create(
        model=DEEPSEEK_MODEL,
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": text},
        ],
        stream=False,
        temperature=temperature,
    )
    return response.choices[0].message.content or ""


_ollama_llm = None
_ollama_llm_temperature: float | None = None


def _get_local_ollama(temperature: float = 0.1):
    """Shared local Ollama chat model (used only by the ``ollama`` refine path)."""
    global _ollama_llm, _ollama_llm_temperature
    # Rebuild only when the requested temperature changes, so AIGC calls (0.7) and
    # refinement calls (0.1) do not thrash the client.
    if _ollama_llm is None or _ollama_llm_temperature != temperature:
        from langchain_ollama import ChatOllama

        from app.config import CHAT_MODEL, OLLAMA_BASE_URL

        _ollama_llm = ChatOllama(model=CHAT_MODEL, base_url=OLLAMA_BASE_URL, temperature=temperature)
        _ollama_llm_temperature = temperature
    return _ollama_llm


def _invoke_ollama(prompt: str, text: str, *, temperature: float = 0.1) -> str:
    """Call the LOCAL Ollama model — regardless of LLM_PROVIDER.

    This used to reuse ``LLMService``, which is built from ``LLM_PROVIDER``. With
    ``LLM_PROVIDER=deepseek`` (the default) an operator who explicitly selected
    ``REFINE_PROVIDER=ollama`` was silently sending the document to DeepSeek: the
    "keep it local" choice leaked document content off the machine and incurred
    API cost, while still enforcing the local 60000-char ceiling.
    """
    response = _get_local_ollama(temperature).invoke(
        [
            {"role": "system", "content": prompt},
            {"role": "user", "content": text},
        ]
    )
    return response.content if hasattr(response, "content") else str(response)


def _call_llm(
    prompt: str,
    text: str,
    provider: str,
    max_retries: int = LLM_RETRY_COUNT,
    temperature: float = 0.1,
) -> str:
    """Send one prompt+document to the selected provider, with retries.

    Replaces the four near-identical ``_call_*`` helpers that previously
    duplicated the truncate/retry/empty-check logic per provider per operation.

    ``temperature`` is exposed because the AIGC features (阅读推广文案 / 策展叙述 /
    社群活动策划) need warmer sampling than document refinement's near-deterministic
    0.1 — at 0.1 every generated 书评 came out as the same formulaic paragraph. Note
    that DeepSeek ignores temperature while thinking mode is enabled.
    """
    text = _truncate(text, _char_limit(provider))
    invoke = _invoke_deepseek if provider == "deepseek" else _invoke_ollama

    last_error: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            result = invoke(prompt, text, temperature=temperature)
            if not result or not result.strip():
                raise ValueError("LLM returned an empty response")
            return result
        except Exception as e:
            last_error = e
            logger.warning("%s attempt %d/%d failed: %s", provider, attempt + 1, max_retries + 1, e)
            if attempt < max_retries:
                time.sleep(1)

    raise last_error  # type: ignore[misc]


def generate_text(
    prompt: str,
    text: str,
    *,
    provider: str = "",
    temperature: float = 0.7,
) -> str:
    """Public one-shot generation for the AIGC features.

    Used by 阅读推广（Tier 1.1）、特藏策展（Tier 2.5）和社群活动策划（Tier 1.2）.
    Blocking by design: callers run it via ``asyncio.to_thread``.

    ``temperature`` defaults to 0.7 here (creative) rather than the 0.1 used for
    document refinement.
    """
    resolved = normalize_refine_provider(provider)
    return _call_llm(prompt, text, resolved, temperature=temperature)


# ============================================================
# DocumentService
# ============================================================


class DocumentService:
    # ---- Text extraction ----

    @staticmethod
    def extract_text_from_pdf(file_path: str) -> str:
        reader = PdfReader(file_path)
        text_parts = [page_text for page in reader.pages if (page_text := page.extract_text())]
        return "\n\n".join(text_parts)

    @staticmethod
    def validate_wechat_url(url: str) -> str:
        """Ensure ``url`` is an http(s) WeChat article on a public host.

        Without this the import endpoint fetched whatever the caller supplied,
        server-side — including ``http://127.0.0.1:...``, link-local addresses
        (cloud metadata) and ``file:``/``ftp:`` schemes. Admin-only, but that is
        exactly the pivot an SSRF is used for.
        """
        candidate = (url or "").strip()
        if not candidate:
            raise ValueError("请提供文章 URL")

        parts = urlsplit(candidate)
        if parts.scheme not in ("http", "https"):
            raise ValueError("仅支持 http/https 链接")
        host = (parts.hostname or "").lower()
        if not host:
            raise ValueError("URL 缺少主机名")

        # Block loopback / private / link-local / reserved literals.
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip is not None and (
            ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
        ):
            raise ValueError("不允许访问内网或本机地址")
        if host in ("localhost",) or host.endswith((".local", ".internal")):
            raise ValueError("不允许访问内网或本机地址")

        return candidate

    # Markers that a WeChat URL returned a wall/error page instead of an article.
    #
    # Discovered empirically: fetching a real article while web_fetch-ing it from
    # outside a browser returned an "环境异常" verification page with HTTP **200**.
    # Because the status code is 200 and the extraction has no content check, the
    # old code silently stored the CAPTCHA text as the article body and reported
    # success — the entry looked imported and was pure garbage.
    _NON_ARTICLE_MARKERS = (
        "环境异常",
        "去验证",
        "poc_token",
        "wappoc_appmsgcaptcha",
        "该内容已被发布者删除",
        "此内容因违规无法查看",
        "参数错误",
        "请在微信客户端打开链接",
    )

    @staticmethod
    def looks_like_non_article(text: str) -> str | None:
        """Return the matched marker when ``text`` is a wall page, else ``None``.

        Kept deliberately narrow: only markers that cannot plausibly appear in a
        genuine library article. A false positive here would block a real import,
        which is worse than storing one bad page.
        """
        if not text:
            return "内容为空"
        head = text[:2000]
        for marker in DocumentService._NON_ARTICLE_MARKERS:
            if marker in head:
                return marker
        # A wall page is short and has almost no prose; a real article is not.
        if len(text.strip()) < 60:
            return "内容过短，可能不是文章正文"
        return None

    @staticmethod
    def scrape_wechat_url(url: str) -> str:
        """Fetch and extract the body of a WeChat public-account article.

        Blocking by design; callers run it in a worker thread.

        Raises ``ValueError`` when the response is a verification/error wall rather
        than an article, so the caller reports a real failure instead of importing
        junk.
        """
        url = DocumentService.validate_wechat_url(url)
        host = urlsplit(url).hostname
        try:
            addresses = {
                ipaddress.ip_address(result[4][0])
                for result in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
            }
        except (OSError, ValueError) as exc:
            raise ValueError("无法解析公众号文章域名") from exc
        if not addresses or any(not address.is_global for address in addresses):
            raise ValueError("不允许访问内网或本机地址")
        # This fetcher imports official public-account articles. Restricting the
        # actual request to WeChat's article host also blocks attacker-owned public
        # domains that could answer DNS differently between validation and connect.
        if host != "mp.weixin.qq.com":
            raise ValueError("仅支持 mp.weixin.qq.com 公众号文章链接")
        parts = urlsplit(url)
        allowed_port = 80 if parts.scheme == "http" else 443
        if parts.port not in (None, allowed_port):
            raise ValueError("公众号文章链接使用了不支持的端口")
        headers = {
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/120.0.0.0 Safari/537.36"
            )
        }
        try:
            with httpx.Client(
                headers=headers,
                timeout=httpx.Timeout(30.0, connect=10.0),
                follow_redirects=False,
                trust_env=False,
            ) as client:
                response = client.get(url)
                if response.is_redirect or response.status_code in (300, 301, 302, 303, 307, 308):
                    raise ValueError("公众号文章链接不允许重定向")
                response.raise_for_status()
                html_text = response.text
        except ValueError:
            raise
        except httpx.HTTPError as e:
            raise ValueError(f"无法访问公众号文章: {e!s}") from e

        soup = BeautifulSoup(html_text, "lxml")

        content_elem = soup.find("div", id="js_content")
        if content_elem:
            body_text = content_elem.get_text(separator="\n")
        else:
            meta = soup.find("meta", property="og:title")
            title = meta.get("content") if meta else ""
            for tag in soup(["script", "style"]):
                tag.decompose()
            lines = [line.strip() for line in soup.get_text(separator="\n").splitlines() if line.strip()]
            body = "\n".join(lines)
            body_text = f"{title}\n{body}" if title else body

        marker = DocumentService.looks_like_non_article(body_text)
        if marker:
            raise ValueError(
                f"抓取到的不是文章正文（命中特征：{marker}）。"
                "微信公众号对非浏览器请求会返回验证页，请改用「手动粘贴正文」导入，"
                "或在浏览器中打开后复制内容。"
            )
        return body_text

    # ---- Text cleaning (before AI) ----

    @staticmethod
    def clean_text(raw_text: str) -> str:
        """Normalise extracted PDF text and strip artefacts, before AI processing."""
        # Control characters (keep newlines and tabs)
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", "", raw_text)
        # Fullwidth -> halfwidth, compose/decompose
        text = unicodedata.normalize("NFKC", text)
        # Collapse runs of blank lines
        text = re.sub(r"\n{3,}", "\n\n", text)

        cleaned: list[str] = []
        for line in (line.strip() for line in text.split("\n")):
            if not line:
                cleaned.append(line)
                continue
            if re.match(r"^\s*\d{1,4}\s*$", line):  # standalone page number
                continue
            if re.match(r"^[-_=*─—]{4,}$", line):  # horizontal rule
                continue
            if re.match(r"^\s*第\s*\d+\s*页", line):  # "第 N 页"
                continue
            cleaned.append(line)

        return re.sub(r"\n\s*\n\s*\n+", "\n\n", "\n".join(cleaned)).strip()

    # ---- Document type detection ----

    @staticmethod
    def _detect_document_type(text: str) -> str:
        """Heuristic document-type detection from a text sample."""
        sample = text[:2000]
        if len(re.findall(r"[\n]?[Q问][：:\s]", sample)) >= 3:
            return "faq"
        if len(re.findall(r"第[一二三四五六七八九十\d]+[章节条]", sample)) >= 2:
            return "regulatory"
        return "default"

    # ---- AI refinement ----

    @staticmethod
    def refine_document(raw_text: str, provider: str = "") -> str:
        """Refine a cleaned document in a single pass (no chunking).

        Raises ValueError when the local model is asked to handle a document
        beyond its context window.
        """
        if not raw_text.strip():
            return raw_text

        provider = normalize_refine_provider(provider)

        if provider == "ollama" and len(raw_text) > DOC_LARGE_THRESHOLD_CHARS:
            raise ValueError(
                f"文档过大（{len(raw_text)} 字符），超出本地模型处理能力。"
                f"请改用 DeepSeek（设置 REFINE_PROVIDER=deepseek 并配置 DEEPSEEK_API_KEY），"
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
        return _call_llm(prompt, raw_text, provider)

    @staticmethod
    def refine_activity(raw_text: str, provider: str = "") -> dict:
        """整理活动正文并抽取结构化字段，**一次调用**完成两件事。

        为什么不复用 `refine_document`：那个返回纯文本，而这里还需要结构化的
        时间/地点/主办。拆成两次调用在批量导入时会翻倍计费（20 条链接 = 40 次调用），
        而模型读同一篇正文时本来就能同时做这两件事。

        返回的字典里每个字段都带 `*_evidence`，调用方必须用
        `activity_service.verify_evidence` 回填校验 —— 一个编造的时间会以「确定」
        的样子展示给学生，所以 AI 说的每句话都要能在原文里找到出处。

        解析失败时返回 `{"content": raw_text, ...}`（原文原样返回）而不是抛异常：
        整理失败不该让导入整体失败，原文仍然可用。
        """
        if not raw_text.strip():
            return {"content": raw_text}

        provider = normalize_refine_provider(provider)
        text = _truncate(raw_text, _char_limit(provider))

        try:
            raw = _call_llm(ACTIVITY_REFINE_PROMPT, text, provider)
        except Exception as exc:
            logger.warning("Activity refinement failed: %s", exc)
            raise

        parsed = _parse_activity_response(raw)
        if parsed is None:
            logger.warning("Activity refinement returned unparseable output; keeping the original")
            return {"content": raw_text, "parse_failed": True}
        # 模型没给 content 时退回原文，绝不写空 —— 正文是活动的本体。
        if not (parsed.get("content") or "").strip():
            parsed["content"] = raw_text
        return parsed

    @staticmethod
    def parse_document_to_entries(refined_text: str, provider: str = "") -> list[dict]:
        """Parse refined text into structured ``{title, content}`` entries.

        Returns an empty list rather than raising when nothing parseable comes
        back, so the caller can fall back to treating the refined text as one
        entry. Only provider/transport errors propagate.
        """
        if not refined_text.strip():
            logger.warning("parse_document_to_entries: empty text")
            return []

        provider = normalize_refine_provider(provider)
        raw = _call_llm(JSON_ENTRIES_PROMPT, refined_text, provider)

        entries = _parse_json_response(raw)
        if not entries:
            logger.warning("No valid entries parsed from the %s response", provider)
            return []

        before = len(entries)
        entries = _deduplicate_entries(entries)
        if len(entries) < before:
            logger.info("Removed %d duplicate entries", before - len(entries))

        logger.info("Parsed %d entries via %s", len(entries), provider)
        return entries

    # ---- Legacy chunking (kept for old-format reindex) ----

    @staticmethod
    def chunk_document(
        text: str, chunk_size: int | None = None, chunk_overlap: int | None = None
    ) -> list[str]:
        return chunk_text(text, chunk_size, chunk_overlap)
