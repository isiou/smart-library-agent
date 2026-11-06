"""AI 解读层。

核心设计约束：事实由确定性计算产出，AI 只写解读。

数字永远来自 SQL 聚合（`space_service` / `collection_insight_service` / 借阅统计），
LLM 只负责把已经算准的数字讲成人话。这样做的三层好处：

  - 幻觉没有藏身之处 —— AI 不生成任何数字，只能引用输入里已有的；
  - 可复核 —— 页面上 AI 解读与确定性洞察并排显示，前者是观点，后者是事实；
  - 可降级 —— LLM 挂了或没配 Key，确定性洞察照常工作，只是少一段叙述。

输出里出现的数字还会做回填校验（`verify_citations`）：如果一个数字在输入事实里
找不到，它会被标记出来。这不是万无一失的防护，但足以让「AI 编了个数」变成可见问题，
而不是悄悄混进结论里。

成本与延迟：一次调用 3–10 秒且要花钱，所以：

  - 只由按钮触发，绝不随页面加载自动调用（生成走 `POST`，读取走 `GET`）；
  - 结果落 `ai_analyses`，键为 `(scope, subject_key)`，`fingerprint` 是输入事实的哈希 ——
    数据变了指纹就变，旧解读自动失效。
"""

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
from app.utils.json_extract import extract_json_object


logger = logging.getLogger(__name__)

# 允许的 scope。新增 scope 时记得同步路由的权限校验。
SCOPE_SPACE = "space"
SCOPE_READER = "reader"

GENERATE_TIMEOUT_HINT = "LLM 未配置或不可用时，确定性洞察仍然可用。"


@dataclass
class AnalysisResult:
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
    # 生成失败的结果不落库：强制重生成失败时不能覆盖上一次成功的缓存。
    failed: bool = False

    def to_dict(self) -> dict:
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
    """输入事实的稳定哈希 —— 数据一变它就变。"""
    payload = json.dumps(facts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _normalise(token: str) -> str:
    return token.replace(",", "").rstrip(".")


def collect_numbers(facts: Any) -> set[str]:
    """事实里出现的所有数字，外加每个比率的百分比写法。

    比率以小数存储（`on_time_rate: 0.9592`），而模型自然会写成 "95.92%"。
    不补上 ×100 的写法，它引用的每个百分比都会被当成编造的数字 —— 真正的信号
    会被噪声淹没。
    """
    text = json.dumps(facts, ensure_ascii=False, default=str)
    tokens = {_normalise(m) for m in _NUMBER.findall(text)}
    for token in list(tokens):
        try:
            value = float(token)
        except ValueError:
            continue
        if 0 < value <= 1:
            # 0.9592 -> "95.92"，以及四舍五入后的 "96"
            tokens.add(f"{value * 100:.2f}".rstrip("0").rstrip("."))
            tokens.add(str(round(value * 100)))
    return tokens


def verify_citations(result_text: str, facts: Any) -> list[str]:
    """返回模型用了、但没有逐字出现在事实里的数字。

    这不是正确性证明，而是一道绊线，而且并不精确：它分不清编造的数字与正确的
    推导。问的是 5.83% 的超时率，模型可能写出超时+释放合计的 "10.3%" —— 数字没错，
    只是输入里没有。这正是事实构建器要预先把显而易见的百分比算好的原因：留下的
    合法推导越少，这里的命中就越接近「模型凭空造了一个数」。

    命中应当被理解为「请核对这个数」，而不是「模型撒谎了」。小于 10 的整数直接忽略：
    「3 条建议」不是数据引用。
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
        # 只忽略小整数（「3 条建议」）；小范围的小数（5.2% 超时率）才是常见编造点。
        if value < 10 and value.is_integer():
            continue
        suspicious.append(match)
    return suspicious


# 生成


def _parse_result(raw: str) -> dict | None:
    """容忍 JSON 对象外围的代码围栏与多余散文。"""
    try:
        return extract_json_object(raw or "")
    except ValueError:
        # 解析不出即返回 None，调用方据此给出「无法解析」提示。
        return None


def build_analysis(
    scope: str,
    subject_key: str,
    facts: dict,
    *,
    instruction: str,
    provider: str = "",
) -> AnalysisResult:
    """同步阻塞的 LLM 调用；调用方用 `app.utils.executors.run_llm` 下放。"""
    fp = fingerprint(facts)
    payload = json.dumps(facts, ensure_ascii=False, indent=2, default=str)
    prompt = f"{SYSTEM_PROMPT}\n\n任务：{instruction}"
    resolved_provider = normalize_refine_provider(provider or None)

    result = AnalysisResult(scope=scope, subject_key=subject_key, fingerprint=fp, provider=resolved_provider)
    try:
        raw = generate_text(prompt, payload, provider=resolved_provider, temperature=0.3)
    except Exception:
        # 原始异常文本会带 provider、URL 等内部信息，不能进入 API 响应或缓存。
        logger.exception("AI analysis failed for scope=%s", scope)
        result.summary = f"AI 解读生成失败，请稍后重试。{GENERATE_TIMEOUT_HINT}"
        result.failed = True
        return result

    parsed = _parse_result(raw)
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
        # 暴露出来而不是藏起来：界面会把它作为面板上的提示展示。
        logger.warning(
            "AI analysis (scope=%s) cited numbers absent from the facts: %s",
            scope,
            result.cited_numbers[:8],
        )
    return result


# 缓存


async def load_cached(session: AsyncSession, scope: str, subject_key: str) -> AiAnalysis | None:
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
    """事实未变时返回缓存结果，否则生成一份新的。"""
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

    # 读缓存的事务不能跨 3–10 秒的 LLM 调用：先释放连接与快照，
    # 生成结束后再按 id 重新取行。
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
        # 线程不可取消，但调用方必须拿到可读结果，而不是一个永久挂起的请求。
        logger.warning("AI analysis timed out for scope=%s", scope)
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
        # 不写库：缓存里的上一次成功结果（如果有）应继续可读。
        return result

    def _apply(row: AiAnalysis) -> None:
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
        # 并发请求先插入同一 (scope, subject_key)：回滚后更新那一行。
        await session.rollback()
        existing = await load_cached(session, scope, subject_key)
        if existing is not None:
            _apply(existing)
            await session.commit()
    return result
