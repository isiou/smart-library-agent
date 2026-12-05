"""确定性事实的 AI 解读与缓存"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import AiAnalysis
from app.prompts.analysis_prompt import SYSTEM_PROMPT
from app.services.document_service import generate_text, normalize_refine_provider
from app.utils.datetimes import as_local_iso, now_local_iso
from app.utils.executors import LLMTimeoutError, run_llm
from app.utils.json_extract import try_extract_json_object


logger = logging.getLogger(__name__)

# 允许的解读 scope 集合
SCOPE_SPACE = "space"
SCOPE_READER = "reader"

GENERATE_TIMEOUT_HINT = "LLM 未配置或不可用时，确定性洞察仍然可用。"


@dataclass
class AnalysisResult:
    """单次解读结果与缓存元数据"""

    scope: str
    subject_key: str
    fingerprint: str
    title: str = ""
    summary: str = ""
    findings: list[dict] = field(default_factory=list)
    actions: list[dict] = field(default_factory=list)
    cited_numbers: list[str] = field(default_factory=list)
    provider: str = ""
    cached: bool = False
    generated_at: str = ""
    # 生成失败的结果不写入缓存
    failed: bool = False

    def to_dict(self) -> dict:
        """转换为可序列化字典

        Returns:
            字典结果
        """
        return {
            "scope": self.scope,
            "subject_key": self.subject_key,
            "title": self.title,
            "summary": self.summary,
            "findings": self.findings,
            "actions": self.actions,
            "cited_numbers": self.cited_numbers,
            "provider": self.provider,
            "cached": self.cached,
            "generated_at": self.generated_at,
        }


# 指纹与回填校验


def fingerprint(facts: Any) -> str:
    """计算输入事实的稳定哈希

    Args:
        facts: 参数值

    Returns:
        文本结果
    """
    payload = json.dumps(facts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _normalise(token: str) -> str:
    """normalise信息"""
    return token.replace(",", "").rstrip(".")


def collect_numbers(facts: Any) -> set[str]:
    """收集事实数字及其百分比写法

    Args:
        facts: 参数值

    Returns:
        处理结果
    """
    text = json.dumps(facts, ensure_ascii=False, default=str)
    tokens = {_normalise(m) for m in _NUMBER.findall(text)}
    for token in list(tokens):
        try:
            value = float(token)
        except ValueError:
            continue
        if 0 < value <= 1:
            # 小数点与百分比的转换样例
            tokens.add(f"{value * 100:.2f}".rstrip("0").rstrip("."))
            tokens.add(str(round(value * 100)))
    return tokens


def verify_citations(result_text: str, facts: Any) -> list[str]:
    """找出事实中未逐字出现的数字

    Args:
        result_text: 文本结果
        facts: 参数值

    Returns:
        处理结果
    """
    allowed = collect_numbers(facts)
    suspicious: list[str] = []
    for match in _NUMBER.findall(result_text):
        token = _normalise(match)
        if token in allowed:
            continue
        try:
            value = float(token)
        except ValueError:
            continue
        # 仅忽略小整数以避免漏判小数编造
        if value < 10 and value.is_integer():
            continue
        suspicious.append(match)
    return suspicious


# 生成


def build_analysis(
    scope: str,
    subject_key: str,
    facts: dict,
    *,
    instruction: str,
    provider: str = "",
) -> AnalysisResult:
    """同步执行模型调用生成解读

    Args:
        scope: 解读范围
        subject_key: 主体键
        facts: 已核准事实数据
        instruction: 文本结果
        provider: 文本结果

    Returns:
        处理结果
    """
    fp = fingerprint(facts)
    payload = json.dumps(facts, ensure_ascii=False, indent=2, default=str)
    prompt = f"{SYSTEM_PROMPT}\n\n任务：{instruction}"
    resolved_provider = normalize_refine_provider(provider or None)

    result = AnalysisResult(scope=scope, subject_key=subject_key, fingerprint=fp, provider=resolved_provider)
    try:
        raw = generate_text(prompt, payload, provider=resolved_provider, temperature=0.3)
    except Exception:
        # 异常原文含内部信息不进入响应或缓存
        logger.exception("AI analysis failed for scope=%s", scope)
        result.summary = f"AI 解读生成失败，请稍后重试。{GENERATE_TIMEOUT_HINT}"
        result.failed = True
        return result

    parsed = try_extract_json_object(raw)
    if not parsed:
        result.summary = "AI 返回的内容无法解析为结构化结果，请重试。"
        result.failed = True
        return result

    result.title = str(parsed.get("title") or "")[:300]
    result.summary = str(parsed.get("summary") or "")
    result.findings = [f for f in (parsed.get("findings") or []) if isinstance(f, dict)][:6]
    result.actions = [a for a in (parsed.get("actions") or []) if isinstance(a, dict)][:5]

    blob = json.dumps(
        {
            "t": result.title,
            "s": result.summary,
            "f": result.findings,
            "a": result.actions,
        },
        ensure_ascii=False,
    )
    result.cited_numbers = verify_citations(blob, facts)
    if result.cited_numbers:
        # 错误信息作为面板提示对外展示
        logger.warning(
            "AI 解读（范围 %s）引用了事实中不存在的数字：%s",
            scope,
            result.cited_numbers[:8],
        )
    return result


# 缓存


async def load_cached(session: AsyncSession, scope: str, subject_key: str) -> AiAnalysis | None:
    """按范围与主语键读取缓存解读

    Args:
        session: 会话参数
        scope: 文本结果
        subject_key: 文本结果

    Returns:
        处理结果
    """
    return (
        await session.execute(
            select(AiAnalysis).where(AiAnalysis.scope == scope, AiAnalysis.subject_key == subject_key)
        )
    ).scalar_one_or_none()


async def analyze(
    session: AsyncSession,
    scope: str,
    facts: dict,
    *,
    instruction: str,
    subject_key: str = "",
    provider: str = "",
    force: bool = False,
) -> AnalysisResult:
    """按事实指纹读取或生成解读

    Args:
        session: 会话参数
        scope: 文本结果
        facts: 字典结果
        instruction: 文本结果
        subject_key: 文本结果
        provider: 文本结果
        force: 布尔结果

    Returns:
        处理结果
    """
    fp = fingerprint(facts)
    cached = await load_cached(session, scope, subject_key)

    if cached and cached.fingerprint == fp and not force:
        return AnalysisResult(
            scope=scope,
            subject_key=subject_key,
            fingerprint=fp,
            title=cached.title or "",
            summary=cached.summary or "",
            findings=cached.findings or [],
            actions=cached.actions or [],
            cited_numbers=cached.cited_numbers or [],
            provider=cached.provider or "",
            cached=True,
            generated_at=as_local_iso(cached.created_at) or "",
        )

    # 生成前释放缓存读取连接
    cached_id = cached.id if cached is not None else None
    await session.commit()

    try:
        result = await run_llm(
            build_analysis,
            scope,
            subject_key,
            facts,
            instruction=instruction,
            provider=provider,
            timeout=90,
        )
    except LLMTimeoutError:
        # 为阻塞调用设置总超时
        logger.warning("范围 %s 的 AI 解读超时", scope)
        result = AnalysisResult(
            scope=scope,
            subject_key=subject_key,
            fingerprint=fp,
            provider=normalize_refine_provider(provider or None),
            summary=f"AI 解读生成失败，请稍后重试。{GENERATE_TIMEOUT_HINT}",
            failed=True,
        )
    result.cached = False
    result.generated_at = now_local_iso()

    if result.failed:
        # 生成失败时保留已有缓存
        return result

    def _apply(row: AiAnalysis) -> None:
        """应用信息"""
        row.fingerprint = fp
        row.title = result.title
        row.summary = result.summary
        row.findings = result.findings
        row.actions = result.actions
        row.cited_numbers = result.cited_numbers
        row.provider = result.provider

    target = await session.get(AiAnalysis, cached_id) if cached_id is not None else None
    if target is not None:
        _apply(target)
    else:
        session.add(
            AiAnalysis(
                scope=scope,
                subject_key=subject_key,
                fingerprint=fp,
                title=result.title,
                summary=result.summary,
                findings=result.findings,
                actions=result.actions,
                cited_numbers=result.cited_numbers,
                provider=result.provider,
            )
        )
    try:
        await session.commit()
    except IntegrityError:
        # 并发插入冲突时回退为更新
        await session.rollback()
        existing = await load_cached(session, scope, subject_key)
        if existing is not None:
            _apply(existing)
            await session.commit()
    return result
