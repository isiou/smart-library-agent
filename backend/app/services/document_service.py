"""文档正文抽取清洗与 AI 整理"""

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


# JSON 多策略解析


def _try_json_parse(text: str) -> list[dict] | None:
    """解析条目数组

    Returns:
        条目字典列表，无合法条目时返回 None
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
            logger.warning("第 %d 条 JSON 不是对象，已跳过", i)
            continue
        title = (item.get("title") or "").strip()
        content = (item.get("content") or "").strip()
        if not title or not content:
            logger.warning("第 %d 条 JSON 缺少标题或正文，已跳过", i)
            continue
        validated.append({"title": title, "content": content})

    return validated or None


def _fallback_split_entries(text: str) -> list[dict]:
    """按分隔符切分并取首行为标题"""
    entries: list[dict] = []
    for i, part in enumerate(p.strip() for p in text.split("---") if p.strip()):
        lines = part.split("\n", 1)
        title = lines[0].strip()[:80]
        content = lines[1].strip() if len(lines) > 1 else part
        if title or content:
            entries.append({"title": title or f"条目{i + 1}", "content": content or title})
    return entries


def _parse_json_response(response_text: str) -> list[dict]:
    """将模型输出解析为条目列表"""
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

    logger.warning("所有 JSON 解析策略均失败，改用分隔符回退")
    return _fallback_split_entries(text)


def _deduplicate_entries(entries: list[dict]) -> list[dict]:
    """按标题前缀去除近似重复条目"""
    seen: set[str] = set()
    result: list[dict] = []
    for entry in entries:
        fingerprint = entry["title"][:30].strip()
        if fingerprint not in seen:
            seen.add(fingerprint)
            result.append(entry)
    return result


# LLM 调用统一入口


def normalize_refine_provider(provider: str | None) -> str:
    """归一化模型提供方标识

    Args:
        provider: 提供方参数

    Returns:
        文本结果

    Raises:
        ValueError: 异常情形
    """
    value = (provider or "").strip().lower()
    if not value:
        return REFINE_PROVIDER
    if value not in ("deepseek", "ollama"):
        raise ValueError(f"refine_provider={provider!r} is not supported; expected 'deepseek' or 'ollama'")
    return value


def _char_limit(provider: str) -> int:
    """读取指定提供方的输入上限"""
    return DEEPSEEK_MAX_INPUT_CHARS if provider == "deepseek" else OLLAMA_MAX_INPUT_CHARS


def _truncate(text: str, limit: int) -> str:
    """truncate信息"""
    if len(text) <= limit:
        return text
    logger.warning("输入 %d 字符超过上限 %d，已截断", limit, len(text))
    return text[:limit] + "\n...(内容过长，已截断)"


_deepseek_client = None


def _get_deepseek_client():
    """获取共享 DeepSeek 客户端"""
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
    """调用 DeepSeek 生成文本"""
    response = _get_deepseek_client().chat.completions.create(
        model=DEEPSEEK_MODEL,
        messages=[
            {"role": "system", "content": prompt},
            {"role": "user", "content": text},
        ],
        stream=False,
        temperature=temperature,
        # 非标准字段须经 extra_body 传递
        extra_body={"thinking": {"type": "disabled"}},
    )
    return response.choices[0].message.content or ""


_ollama_llm = None
_ollama_llm_temperature: float | None = None


def _get_local_ollama(temperature: float = 0.1):
    """文档整理用的本地对话模型"""
    global _ollama_llm, _ollama_llm_temperature
    # 仅温度变化时重建本地客户端
    if _ollama_llm is None or _ollama_llm_temperature != temperature:
        from langchain_ollama import ChatOllama

        from app.config import OLLAMA_BASE_URL, OLLAMA_CHAT_MODEL

        _ollama_llm = ChatOllama(
            model=OLLAMA_CHAT_MODEL,
            base_url=OLLAMA_BASE_URL,
            temperature=temperature,
            # 超时经客户端参数传至传输层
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
    """调用本地模型整理文档"""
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
    """向指定提供方提交提示词并校验响应"""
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
            logger.warning("%s 第 %d/%d 次尝试失败：%s", provider, attempt + 1, max_retries + 1, e)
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
    """一次性生成入口

    Args:
        prompt: 文本结果
        text: 文本结果
        provider: 文本结果
        temperature: 浮点结果

    Returns:
        文本结果
    """
    resolved = normalize_refine_provider(provider)
    return _call_llm(prompt, text, resolved, temperature=temperature)


class DocumentService:
    """文档抽取清洗与整理工具集"""

    # 正文抽取

    @staticmethod
    def pdf_page_count(file_path: str) -> int:
        """读取 PDF 页数

        Args:
            file_path: 文本结果

        Returns:
            整数结果
        """
        return len(PdfReader(file_path).pages)

    @staticmethod
    def extract_text_from_pdf(file_path: str, max_pages: int | None = None) -> str:
        """抽取 PDF 全文

        Args:
            file_path: 文本结果
            max_pages: 参数值

        Returns:
            文本结果

        Raises:
            ValueError: 异常情形
        """
        reader = PdfReader(file_path)
        if max_pages is not None and len(reader.pages) > max_pages:
            raise ValueError(f"这个 PDF 超过 {max_pages} 页，无法解析")
        text_parts = [page_text for page in reader.pages if (page_text := page.extract_text())]
        return "\n\n".join(text_parts)

    @staticmethod
    def validate_wechat_url(url: str) -> str:
        """校验抓取地址的协议与主机

        Args:
            url: 文本结果

        Returns:
            文本结果

        Raises:
            ValueError: 异常情形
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

        # 拒绝对字面内网地址发起请求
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

    # 识别验证页与错误页的响应特征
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
        """检测文本是否为验证页或错误页

        Args:
            text: 文本结果

        Returns:
            处理结果
        """
        if not text:
            return "内容为空"
        head = text[:2000]
        for marker in DocumentService._NON_ARTICLE_MARKERS:
            if marker in head:
                return marker
        # 验证页正文极短
        if len(text.strip()) < 60:
            return "内容过短，可能不是文章正文"
        return None

    @staticmethod
    def scrape_wechat_url(url: str) -> str:
        """抓取公众号文章正文

        Raises:
            ValueError: 地址不合法或抓取失败

        Args:
            url: 文本结果

        Returns:
            文本结果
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
        # 锁定主机地址以防重绑定攻击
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

    # AI 之前的正文清洗

    @staticmethod
    def clean_text(raw_text: str) -> str:
        """规整抽取文本并去除杂质

        Args:
            raw_text: 文本结果

        Returns:
            文本结果
        """
        # 保留换行与制表符的控制字符清理
        text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", "", raw_text)
        # 全角转半角并统一字符形态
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
            if re.match(r"^\s*第\s*\d+\s*页", line):  # 页眉
                continue
            cleaned.append(line)

        return re.sub(r"\n\s*\n\s*\n+", "\n\n", "\n".join(cleaned)).strip()

    # 文档类型判定

    @staticmethod
    def _detect_document_type(text: str) -> str:
        """按文本样本判断文档类型"""
        sample = text[:2000]
        if len(re.findall(r"[\n]?[Q问][：:\s]", sample)) >= 3:
            return "faq"
        if len(re.findall(r"第[一二三四五六七八九十\d]+[章节条]", sample)) >= 2:
            return "regulatory"
        return "default"

    # AI 整理

    @staticmethod
    def refine_document(raw_text: str, provider: str = "") -> str:
        """整理清洗后的文档

        Args:
            raw_text: 文本结果
            provider: 文本结果

        Returns:
            文本结果

        Raises:
            ValueError: 异常情形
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
            "整理文档 %d 字符，类型 %s，提供方 %s",
            len(raw_text),
            doc_type,
            provider,
        )
        return _call_llm(prompt, raw_text, provider)

    @staticmethod
    def refine_activity(raw_text: str, provider: str = "") -> dict:
        """整理活动正文并抽取字段

        Returns:
            含正文与结构化字段的字典

        Args:
            raw_text: 文本结果
            provider: 文本结果
        """
        if not raw_text.strip():
            return {"content": raw_text}

        provider = normalize_refine_provider(provider)
        text = _truncate(raw_text, _char_limit(provider))

        try:
            raw = _call_llm(ACTIVITY_REFINE_PROMPT, text, provider)
        except Exception as exc:
            logger.warning("活动整理失败：%s", exc)
            raise

        parsed = try_extract_json_object(raw)
        if parsed is None:
            logger.warning("活动整理返回无法解析的结果，保留原文")
            return {"content": raw_text, "parse_failed": True}
        # 正文缺失时退回原文而非写空
        if not (parsed.get("content") or "").strip():
            parsed["content"] = raw_text
        return parsed

    @staticmethod
    def parse_document_to_entries(refined_text: str, provider: str = "") -> list[dict]:
        """将整理结果解析为条目

        Args:
            refined_text: 文本结果
            provider: 文本结果

        Returns:
            处理结果
        """
        if not refined_text.strip():
            logger.warning("文档解析入参为空文本")
            return []

        provider = normalize_refine_provider(provider)
        raw = _call_llm(JSON_ENTRIES_PROMPT, refined_text, provider)

        entries = _parse_json_response(raw)
        if not entries:
            logger.warning("%s 响应中未解析出有效条目", provider)
            return []

        before = len(entries)
        entries = _deduplicate_entries(entries)
        if len(entries) < before:
            logger.info("已移除 %d 条重复条目", before - len(entries))

        logger.info("经 %s 解析 %d 条目", len(entries), provider)
        return entries

    # 旧格式重建索引用的分块入口

    @staticmethod
    def chunk_document(
        text: str, chunk_size: int | None = None, chunk_overlap: int | None = None
    ) -> list[str]:
        """遗留分块入口

        Args:
            text: 文本
            chunk_size: 分块字符数
            chunk_overlap: 分块重叠字符数

        Returns:
            处理结果
        """
        return chunk_text(text, chunk_size, chunk_overlap)
