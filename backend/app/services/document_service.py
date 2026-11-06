"""文档入库：PDF/公众号正文抽取、清洗、AI 整理与条目解析。

整理模型由 `REFINE_PROVIDER` 选择：`deepseek`（默认，云端 API，上下文大、无本地
模型体积上限）或 `ollama`（本地模型，输入受 `OLLAMA_MAX_INPUT_CHARS` 限制）。

API key 只从 `DEEPSEEK_API_KEY` 读取，不接受按请求传入。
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
from app.utils.chunker import chunk_text
from app.utils.json_extract import extract_json_object


logger = logging.getLogger(__name__)


# JSON 解析辅助（多策略）


def _try_json_parse(text: str) -> list[dict] | None:
    """把文本解析成 {title, content} 对象数组。

    解析失败或没有任何合法条目时返回 None。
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
    """兜底策略：按 '---' 切分，每段首行当作标题。"""
    entries: list[dict] = []
    for i, part in enumerate(p.strip() for p in text.split("---") if p.strip()):
        lines = part.split("\n", 1)
        title = lines[0].strip()[:80]
        content = lines[1].strip() if len(lines) > 1 else part
        if title or content:
            entries.append({"title": title or f"条目{i + 1}", "content": content or title})
    return entries


def _parse_activity_response(raw: str) -> dict | None:
    """解析活动整理 JSON，容忍 Markdown 围栏与前后散文。

    失败返回 `None`（不是 `{}`），调用方据此区分「模型答坏了」与「模型答了但字段
    为空」：前者要保留原文，后者是合法结果（正文里确实没写）。
    """
    try:
        return extract_json_object(raw or "")
    except ValueError:
        # 解析不出即返回 None，调用方据此保留原文。
        return None


def _parse_json_response(response_text: str) -> list[dict]:
    """把 LLM 响应解析成 {title, content} 字典列表。

    与 `app.utils.json_extract` 是两套独立实现，不要合并：那边只负责从文本里取出
    一个 JSON 对象/数组、失败即抛 `ValueError`；这里额外做逐条校验（丢掉缺标题或
    缺正文的项、把单个对象包成数组），按优先级依次尝试四种策略，最后退回 `---`
    切分且永不抛异常 —— 调用方依赖「解析不出来就用整段文本兜底」。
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
    """按标题前 30 字符去重近似重复的条目。"""
    seen: set[str] = set()
    result: list[dict] = []
    for entry in entries:
        fingerprint = entry["title"][:30].strip()
        if fingerprint not in seen:
            seen.add(fingerprint)
            result.append(entry)
    return result


def _deduplicate_paragraphs(paragraphs: list[str]) -> list[str]:
    """按前缀指纹去重近似重复的段落。"""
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


# 统一的 LLM 调用入口


def normalize_refine_provider(provider: str | None) -> str:
    """把调用方传入的 provider 名收敛到受支持的取值。

    未识别的取值一律抛错，不得落回本地分支：拼写错误（`DeepSeek`、`gpt`）一旦
    静默走本地路径，100000 字符的上限就被换成 6000 并截断文档。
    """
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
    """返回共享的 DeepSeek OpenAI 客户端。

    SDK 默认只给 600 秒读超时且会自行重试；重试统一由 `_call_llm` 计数，
    客户端必须关掉内建重试，否则一次请求的实际尝试次数会成倍放大。
    """
    global _deepseek_client
    if _deepseek_client is None:
        from openai import OpenAI

        _deepseek_client = OpenAI(
            api_key=DEEPSEEK_API_KEY,
            base_url=DEEPSEEK_BASE_URL,
            timeout=httpx.Timeout(
                connect=LLM_CONNECT_TIMEOUT_SECONDS,
                read=LLM_READ_TIMEOUT_SECONDS,
                write=LLM_READ_TIMEOUT_SECONDS,
                pool=LLM_CONNECT_TIMEOUT_SECONDS,
            ),
            max_retries=0,
        )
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
            # langchain-ollama 没有独立的 timeout 字段；`client_kwargs` 会原样传给
            # `ollama.Client`，其中的 `timeout` 最终交给 httpx。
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
    """调用本地 Ollama 模型，与 `LLM_PROVIDER` 无关。

    回归绊线：这里必须直接构造本地模型，不能复用按 `LLM_PROVIDER` 构造的 `LLMService` ——
    默认 provider 是 `deepseek`，运维显式选了 `REFINE_PROVIDER=ollama` 时文档仍会被
    发给 DeepSeek：「数据不出本机」的承诺失效，并且照样计费、照样按本地上限截断。
    截断上限由 `_char_limit` 决定（本地默认 6000，即 `OLLAMA_MAX_INPUT_CHARS`），
    与 60000 的 `DOC_LARGE_THRESHOLD_CHARS` 拒收阈值不是一回事。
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
    """把一条提示词 + 文档发给指定 provider，带重试。

    截断、重试、空响应检查只在这里做一次，不要再按 provider / 操作各写一份。

    `temperature` 必须暴露：AIGC（阅读推广文案 / 策展叙述 / 社群活动策划）需要比
    文档整理那种近乎确定的 0.1 更暖的采样 —— 0.1 时生成的每篇书评都是同一段套话。
    DeepSeek 开启思考模式时会忽略该参数。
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
    """AIGC 功能用的一次性生成入口。

    调用方：阅读推广（Tier 1.1）、特藏策展（Tier 2.5）、社群活动策划（Tier 1.2）。
    刻意保持同步阻塞，调用方用 `app.utils.executors.run_llm` 下放到 LLM 专用线程池。

    默认 `temperature=0.7`（创作），高于文档整理的 0.1。
    """
    resolved = normalize_refine_provider(provider)
    return _call_llm(prompt, text, resolved, temperature=temperature)


class DocumentService:
    # 正文抽取

    @staticmethod
    def pdf_page_count(file_path: str) -> int:
        """只读页数，供上传端在启动处理流水线前快速拒绝超大 PDF。"""
        return len(PdfReader(file_path).pages)

    @staticmethod
    def extract_text_from_pdf(file_path: str, max_pages: int | None = None) -> str:
        reader = PdfReader(file_path)
        if max_pages is not None and len(reader.pages) > max_pages:
            raise ValueError(f"这个 PDF 超过 {max_pages} 页，无法解析")
        text_parts = [page_text for page in reader.pages if (page_text := page.extract_text())]
        return "\n\n".join(text_parts)

    @staticmethod
    def validate_wechat_url(url: str) -> str:
        """校验 `url` 是公网主机上的 http(s) 公众号文章链接。

        SSRF 防线第一层：协议白名单 + 字面 IP 黑名单 + 主机名黑名单。缺了它，导入
        端点会替调用方抓取任意地址 —— `http://127.0.0.1:...`、链路本地地址（云
        元数据）、`file:`/`ftp:` 协议。端点虽限管理员，但这正是 SSRF 用来横向
        移动的支点。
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

    # 命中这些特征说明公众号返回的是验证页/错误页，而不是文章正文。
    # 实测：非浏览器请求抓真实文章会返回「环境异常」验证页，而 HTTP 状态码是 200。
    # 状态码 200 且抽取环节不校验内容时，验证页文字会被当成正文入库并报告导入成功。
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
        """`text` 是墙页时返回命中的特征串，否则返回 `None`。

        刻意收窄：只放真正文章里不可能出现的特征。误判会挡住一次正常导入，比存下
        一张坏页面更糟。
        """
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
        """抓取并抽取公众号文章正文。

        刻意保持同步阻塞，调用方把它下放到工作线程。

        回答是验证页/错误页而不是文章时抛 `ValueError`，让调用方报出真实失败，
        而不是把垃圾入库。

        SSRF 另外两层防线在这里：`socket.getaddrinfo` 解析后复查每一个地址
        （挡 DNS rebinding），以及 `follow_redirects=False` + 显式拒绝 3xx +
        `trust_env=False` —— 重定向和代理环境变量都能绕过前两层的地址检查。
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
        # 把实际请求锁死在微信文章主机上：攻击者自有的公网域名即使能在校验与建连之间
        # 改写 DNS，也拿不到这次请求。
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
        """一次性整理清洗后的文档（不分块）。

        本地模型遇到超出上下文的文档时抛 ValueError。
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
        """整理活动正文并抽取结构化字段，一次调用完成两件事。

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
        """把整理后的文本解析成结构化的 `{title, content}` 条目。

        解析不出内容时返回空列表而不抛异常，调用方据此把整理后的文本当作单条条目
        兜底；只有 provider / 传输层错误才向上抛。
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

    # 遗留分块（供旧格式重建索引）

    @staticmethod
    def chunk_document(
        text: str, chunk_size: int | None = None, chunk_overlap: int | None = None
    ) -> list[str]:
        return chunk_text(text, chunk_size, chunk_overlap)
