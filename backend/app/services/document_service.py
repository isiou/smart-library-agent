"""文档入库：PDF/公众号正文抽取、清洗、AI 整理与条目解析。"""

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
import httpx2
from bs4 import BeautifulSoup
from pypdf import PdfReader

from app.config import (
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    DEEPSEEK_MAX_INPUT_CHARS,
    DEEPSEEK_MODEL,
    DOC_LARGE_THRESHOLD_CHARS,
    LLM_CONNECT_TIMEOUT_SECONDS,
    LLM_READ_TIMEOUT_SECONDS,
    LLM_RETRY_COUNT,
    OLLAMA_MAX_INPUT_CHARS,
    REFINE_PROVIDER,
)
from app.prompts import (
    ACTIVITY_REFINE_PROMPT,
    JSON_ENTRIES_PROMPT,
    REFINE_PROMPTS,
)
from app.services.deepseek.endpoints import api_base
from app.utils.chunker import chunk_text
from app.utils.json_extract import try_extract_json_object


logger = logging.getLogger(__name__)


# JSON 解析辅助（多策略）


def _try_json_parse(text: str) -> list[dict] | None:
    """把文本解析成 {title, content} 对象数组，失败或无合法条目时返回 None。"""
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
    """兜底策略：按 '---' 切分，每段首行当作标题。"""
    entries: list[dict] = []
    for i, part in enumerate(p.strip() for p in text.split("---") if p.strip()):
        lines = part.split("\n", 1)
        title = lines[0].strip()[:80]
        content = lines[1].strip() if len(lines) > 1 else part
        if title or content:
            entries.append({"title": title or f"条目{i + 1}", "content": content or title})
    return entries


def _parse_json_response(response_text: str) -> list[dict]:
    """把 LLM 响应解析成 {title, content} 字典列表，多策略尝试且永不抛异常。"""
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
    """按标题前 30 字符去重近似重复的条目。"""
    seen: set[str] = set()
    result: list[dict] = []
    for entry in entries:
        fingerprint = entry["title"][:30].strip()
        if fingerprint not in seen:
            seen.add(fingerprint)
            result.append(entry)
    return result


# 统一的 LLM 调用入口


def normalize_refine_provider(provider: str | None) -> str:
    """把 provider 名收敛到受支持的取值，未识别时抛错而不落回本地分支。"""
    value = (provider or "").strip().lower()
    if not value:
        return REFINE_PROVIDER
    if value not in ("deepseek", "ollama"):
        raise ValueError(f"refine_provider={provider!r} is not supported; expected 'deepseek' or 'ollama'")
    return value


def _char_limit(provider: str) -> int:
    """该 provider 的输入上限。"""
    return DEEPSEEK_MAX_INPUT_CHARS if provider == "deepseek" else OLLAMA_MAX_INPUT_CHARS


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    logger.warning("Input exceeds %d chars (%d), truncating", limit, len(text))
    return text[:limit] + "\n...(内容过长，已截断)"


_deepseek_client = None


def _get_deepseek_client():
    """返回共享的 DeepSeek 客户端，内建重试关闭、重试统一由 `_call_llm` 计数。"""
    global _deepseek_client
    if _deepseek_client is None:
        from openai import OpenAI

        _deepseek_client = OpenAI(
            api_key=DEEPSEEK_API_KEY,
            base_url=api_base(DEEPSEEK_BASE_URL),
            timeout=httpx2.Timeout(
                connect=LLM_CONNECT_TIMEOUT_SECONDS,
                read=LLM_READ_TIMEOUT_SECONDS,
                write=LLM_READ_TIMEOUT_SECONDS,
                pool=LLM_CONNECT_TIMEOUT_SECONDS,
            ),
            max_retries=0,
        )
    return _deepseek_client


def _invoke_deepseek(prompt: str, text: str, *, temperature: float = 0.1) -> str:
    """调用 DeepSeek Chat Completions 生成文本。

    文档规定思考模式默认开启且 effort 为 high，而思考模式不支持 temperature。
    文档整理要的是可复现的抽取结果，因此显式关闭思考，让 temperature 生效。
    """
    response = _get_deepseek_client().chat.completions.create(
        model=DEEPSEEK_MODEL,
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": text},
        ],
        stream=False,
        temperature=temperature,
        # OpenAI SDK 必须把非标准字段放进 extra_body；直接传会被忽略。
        extra_body={"thinking": {"type": "disabled"}},
    )
    return response.choices[0].message.content or ""


_ollama_llm = None
_ollama_llm_temperature: float | None = None


def _get_local_ollama(temperature: float = 0.1):
    """共享的本地 Ollama 对话模型（只供 `ollama` 整理路径使用）。"""
    global _ollama_llm, _ollama_llm_temperature
    # 只在温度变化时重建：AIGC 用 0.7、文档整理用 0.1，否则每次调用都要新建客户端。
    if _ollama_llm is None or _ollama_llm_temperature != temperature:
        from langchain_ollama import ChatOllama

        from app.config import OLLAMA_BASE_URL, OLLAMA_CHAT_MODEL

        _ollama_llm = ChatOllama(
            model=OLLAMA_CHAT_MODEL,
            base_url=OLLAMA_BASE_URL,
            temperature=temperature,
            # timeout 经 client_kwargs 传给 ollama.Client，最终落到 httpx。
            client_kwargs={
                "timeout": httpx.Timeout(
                    connect=LLM_CONNECT_TIMEOUT_SECONDS,
                    read=LLM_READ_TIMEOUT_SECONDS,
                    write=LLM_READ_TIMEOUT_SECONDS,
                    pool=LLM_CONNECT_TIMEOUT_SECONDS,
                )
            },
            async_client_kwargs={
                "timeout": httpx.Timeout(
                    connect=LLM_CONNECT_TIMEOUT_SECONDS,
                    read=LLM_READ_TIMEOUT_SECONDS,
                    write=LLM_READ_TIMEOUT_SECONDS,
                    pool=LLM_CONNECT_TIMEOUT_SECONDS,
                )
            },
        )
        _ollama_llm_temperature = temperature
    return _ollama_llm


def _invoke_ollama(prompt: str, text: str, *, temperature: float = 0.1) -> str:
    """调用本地 Ollama 模型，独立于 `LLM_PROVIDER`，保证整理数据不出本机。"""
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
    """把提示词与文档发给指定 provider，截断、重试与空响应检查统一在此。"""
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
    """AIGC 功能用的一次性生成入口，同步阻塞，调用方经 `run_llm` 下放线程池。"""
    resolved = normalize_refine_provider(provider)
    return _call_llm(prompt, text, resolved, temperature=temperature)


class DocumentService:
    """文档抽取、清洗与 AI 整理的静态方法集合。"""

    # 正文抽取

    @staticmethod
    def pdf_page_count(file_path: str) -> int:
        """只读页数，供上传端在启动处理流水线前快速拒绝超大 PDF。"""
        return len(PdfReader(file_path).pages)

    @staticmethod
    def extract_text_from_pdf(file_path: str, max_pages: int | None = None) -> str:
        """抽取 PDF 全文，超过页数上限时抛 ValueError。"""
        reader = PdfReader(file_path)
        if max_pages is not None and len(reader.pages) > max_pages:
            raise ValueError(f"这个 PDF 超过 {max_pages} 页，无法解析")
        text_parts = [page_text for page in reader.pages if (page_text := page.extract_text())]
        return "\n\n".join(text_parts)

    @staticmethod
    def validate_wechat_url(url: str) -> str:
        """SSRF 第一层：校验协议白名单、字面 IP 与主机名黑名单。"""
        candidate = (url or "").strip()
        if not candidate:
            raise ValueError("请提供文章 URL")

        parts = urlsplit(candidate)
        if parts.scheme not in ("http", "https"):
            raise ValueError("仅支持 http/https 链接")
        host = (parts.hostname or "").lower()
        if not host:
            raise ValueError("URL 缺少主机名")

        # 拒绝字面 IP 里的环回 / 内网 / 链路本地 / 保留 / 组播地址。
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

    # 命中这些特征说明返回的是验证页/错误页；微信对非浏览器请求会以 HTTP 200 返回验证页。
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
        """`text` 是验证页/错误页时返回命中的特征串，否则返回 None。"""
        if not text:
            return "内容为空"
        head = text[:2000]
        for marker in DocumentService._NON_ARTICLE_MARKERS:
            if marker in head:
                return marker
        # 墙页很短且几乎没有正文；真实文章不是。
        if len(text.strip()) < 60:
            return "内容过短，可能不是文章正文"
        return None

    @staticmethod
    def scrape_wechat_url(url: str) -> str:
        """抓取并抽取公众号文章正文（DNS 复查、禁重定向与代理），调用方须下放工作线程。

        Raises:
            ValueError: 地址不合法、命中验证页或抓取失败。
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
        # 锁死微信文章主机，防校验与建连之间的 DNS rebinding。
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
                if response.is_redirect or response.status_code in (
                    300,
                    301,
                    302,
                    303,
                    307,
                    308,
                ):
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

    # 正文清洗（AI 之前）

    @staticmethod
    def clean_text(raw_text: str) -> str:
        """规整抽取到的 PDF 文本并去掉杂质，供后续 AI 处理。"""
        # 控制字符（保留换行与制表符）
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", "", raw_text)
        # 全角转半角，并做组合/分解归一
        text = unicodedata.normalize("NFKC", text)
        # 合并连续空行
        text = re.sub(r"\n{3,}", "\n\n", text)

        cleaned: list[str] = []
        for line in (line.strip() for line in text.split("\n")):
            if not line:
                cleaned.append(line)
                continue
            if re.match(r"^\s*\d{1,4}\s*$", line):  # 独立页码行
                continue
            if re.match(r"^[-_=*─—]{4,}$", line):  # 分隔线
                continue
            if re.match(r"^\s*第\s*\d+\s*页", line):  # 「第 N 页」页眉
                continue
            cleaned.append(line)

        return re.sub(r"\n\s*\n\s*\n+", "\n\n", "\n".join(cleaned)).strip()

    # 文档类型判定

    @staticmethod
    def _detect_document_type(text: str) -> str:
        """按文本样本启发式判断文档类型。"""
        sample = text[:2000]
        if len(re.findall(r"[\n]?[Q问][：:\s]", sample)) >= 3:
            return "faq"
        if len(re.findall(r"第[一二三四五六七八九十\d]+[章节条]", sample)) >= 2:
            return "regulatory"
        return "default"

    # AI 整理

    @staticmethod
    def refine_document(raw_text: str, provider: str = "") -> str:
        """一次性整理清洗后的文档，本地模型遇超大文档时抛 ValueError。"""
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
        """整理活动正文并抽取结构化字段，解析失败时原样返回原文。

        Returns:
            含 `content` 与结构化字段的字典，每个字段带 `*_evidence`，
            调用方须经 `activity_service.verify_evidence` 回填校验。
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

        parsed = try_extract_json_object(raw)
        if parsed is None:
            logger.warning("Activity refinement returned unparseable output; keeping the original")
            return {"content": raw_text, "parse_failed": True}
        # 模型没给 content 时退回原文，绝不写空 —— 正文是活动的本体。
        if not (parsed.get("content") or "").strip():
            parsed["content"] = raw_text
        return parsed

    @staticmethod
    def parse_document_to_entries(refined_text: str, provider: str = "") -> list[dict]:
        """把整理后的文本解析成 `{title, content}` 条目，解析不出时返回空列表而不抛异常。"""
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

    # 遗留分块（供旧格式重建索引）

    @staticmethod
    def chunk_document(
        text: str, chunk_size: int | None = None, chunk_overlap: int | None = None
    ) -> list[str]:
        """遗留分块入口，供旧格式重建索引。

        Args:
            text: 文本
            chunk_size: 分块字符数
            chunk_overlap: 分块重叠字符数
        """
        return chunk_text(text, chunk_size, chunk_overlap)
