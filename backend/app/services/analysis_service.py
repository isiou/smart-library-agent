"""AI 解读层。

## 核心设计约束

**事实由确定性计算产出，AI 只写解读。**

数字永远来自 SQL 聚合（`space_service` / `collection_insight_service` / 借阅统计），
LLM 只负责把已经算准的数字讲成人话。这样做的三层好处：

1. **幻觉没有藏身之处** —— AI 不生成任何数字，只能引用输入里已有的；
2. **可复核** —— 页面上 AI 解读与确定性洞察**并排显示**，前者是观点，后者是事实；
3. **可降级** —— LLM 挂了或没配 Key，确定性洞察照常工作，只是少一段叙述。

输出里出现的数字还会做**回填校验**（`verify_citations`）：如果一个数字在输入事实里
找不到，它会被标记出来。这不是万无一失的防护，但足以让"AI 编了个数"变成可见问题，
而不是悄悄混进结论里。

## 成本与延迟

一次调用 3–10 秒且要花钱，所以：

* **只由按钮触发**，绝不随页面加载自动调用（`POST` 而非 `GET`）；
* 结果落 `ai_analyses`，键为 `(scope, subject_key)`，`fingerprint` 是输入事实的哈希 ——
  数据变了指纹就变，旧解读自动失效，不会拿过期结论糊弄人。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import AiAnalysis
from app.services.document_service import generate_text
from app.utils.json_extract import extract_json_object


logger = logging.getLogger(__name__)

# 允许的 scope。新增 scope 时记得同步路由的权限校验。
SCOPE_SPACE = "space"
SCOPE_READER = "reader"
SCOPE_DASHBOARD = "dashboard"

GENERATE_TIMEOUT_HINT = "LLM 未配置或不可用时，确定性洞察仍然可用。"


SYSTEM_PROMPT = (
    "你是图书馆的数据解读员。用户会给你一份**已经算好的结构化统计事实**，"
    "你的任务是解读它，而不是重新计算。\n"
    "\n"
    "硬性要求：\n"
    "1. **只能引用给定事实中的数字**，绝对不要自己推算、估算或引入外部数据。\n"
    "2. 如果事实不足以支撑某个结论，就明说「数据不足以判断」，不要猜测。\n"
    "3. 区分「事实」与「建议」：事实来自数据，建议是你的推断，两者要能分辨。\n"
    "4. 建议要**具体到这份数据**。不要写「建议优化服务」这类放到任何报告里都成立的话。\n"
    "5. 不要复述全部输入，只讲值得注意的模式、异常与关联。\n"
    "\n"
    "输出必须是 JSON 对象，不要 Markdown 代码块围栏、不要任何解释文字：\n"
    '{"title":"一句话标题","summary":"150-250 字总述",'
    '"findings":[{"point":"发现的模式或异常","evidence":"支撑它的数字"}],'
    '"actions":[{"action":"具体建议","rationale":"为什么这么建议"}]}\n'
    "findings 给 1-5 条、actions 给 0-4 条；事实不足时可以少写，绝不为了凑数编造。"
)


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


# ============================================================
# 指纹与回填校验
# ============================================================


def fingerprint(facts: Any) -> str:
    """输入事实的稳定哈希 —— 数据一变它就变。"""
    payload = json.dumps(facts, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _normalise(token: str) -> str:
    return token.replace(",", "").rstrip(".")


def collect_numbers(facts: Any) -> set[str]:
    """事实里出现的所有数字，外加每个比率的百分比写法。

    比率以小数存储（``on_time_rate: 0.9592``），而模型自然会写成 "95.92%"。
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
    """返回模型用了、但**没有逐字**出现在事实里的数字。

    这不是正确性证明，而是一道**绊线**，而且并不精确：它分不清编造的数字与正确的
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
        if value < 10:
            continue
        suspicious.append(match)
    return suspicious


# ============================================================
# 生成
# ============================================================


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
    """同步阻塞的 LLM 调用；调用方用 ``asyncio.to_thread`` 下放。"""
    fp = fingerprint(facts)
    payload = json.dumps(facts, ensure_ascii=False, indent=2, default=str)
    prompt = f"{SYSTEM_PROMPT}\n\n任务：{instruction}"

    result = AnalysisResult(scope=scope, subject_key=subject_key, fingerprint=fp)
    try:
        raw = generate_text(prompt, payload, provider=provider, temperature=0.3)
    except Exception as exc:
        logger.warning("AI analysis failed for scope=%s: %s", scope, exc)
        result.summary = f"AI 解读生成失败：{exc}。{GENERATE_TIMEOUT_HINT}"
        return result

    parsed = _parse_result(raw)
    if not parsed:
        result.summary = "AI 返回的内容无法解析为结构化结果，请重试。"
        return result

    result.title = str(parsed.get("title") or "")[:300]
    result.summary = str(parsed.get("summary") or "")
    result.findings = [f for f in (parsed.get("findings") or []) if isinstance(f, dict)][:6]
    result.actions = [a for a in (parsed.get("actions") or []) if isinstance(a, dict)][:5]

    blob = json.dumps(
        {"t": result.title, "s": result.summary, "f": result.findings, "a": result.actions},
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


# ============================================================
# 缓存
# ============================================================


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
            generated_at=cached.created_at.isoformat() if cached.created_at else "",
        )

    result = await asyncio.to_thread(
        build_analysis, scope, subject_key, facts, instruction=instruction, provider=provider
    )
    result.cached = False
    result.generated_at = datetime.now(UTC).isoformat()

    if cached:
        cached.fingerprint = fp
        cached.title = result.title
        cached.summary = result.summary
        cached.findings = result.findings
        cached.actions = result.actions
        cached.cited_numbers = result.cited_numbers
        cached.provider = result.provider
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
    await session.commit()
    return result
