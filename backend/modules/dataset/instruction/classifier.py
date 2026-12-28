"""文档智能路由 — 移植自 IntelliData-Forge scripts/auto_pipeline.ts classifyDocumentType.

三层路由：投研/风险正则快速路由 → LLM 四分类 → 正则兜底。
返回 IntelliData 原始类别 ID（保持提示词原样），由 CATEGORY_TO_DOMAIN
映射到 WindEye 域 key（对应 configs/ 文件名）。
"""

from __future__ import annotations

import json
import logging
import re

from .llm_client import call_llm

logger = logging.getLogger(__name__)

# IntelliData 类别 → WindEye 数据域 key（= configs/ 配置文件名）
CATEGORY_TO_DOMAIN = {
    "company_sentiment": "news_sentiment",
    "risk_event": "risk_event",
    "investment_research_advisory": "research_advisory",
    "capital_market_laws_regulations": "regulation",
}
VALID_CATEGORIES = set(CATEGORY_TO_DOMAIN)

# 投研、投顾及投教材料通常带有明确的文档类型标识，优先于公告和法规关键词路由
_INVESTMENT_RESEARCH_MARKER = re.compile(
    r"证券研究报告|行业研究报告|公司研究报告|投资策略报告|深度研究报告|点评报告|晨会纪要|研报"
    r"|投资评级|评级调整|目标价|盈利预测|估值分析|首次覆盖|投资顾问|投顾服务|资产配置报告"
    r"|风险承受能力评估|投资者适当性|适当性匹配|投资者教育|投教基地|投资者调查报告"
    r"|投资者状况调查|投资行为调查|问卷调查报告|权益保护案例|纠纷调解案例",
    re.I,
)

# 上市公司风险公告特征明确，优先本地识别，避免被"交易所/规则"等正文措辞误分到法规类别
_RISK_EVENT_KEYWORD = re.compile(
    r"退市风险警示|其他风险警示|终止上市|交易异常波动|股票交易风险提示|停复牌|停牌|复牌"
    r"|撤销.{0,12}风险警示|实施.{0,12}风险警示|继续实施.{0,12}风险警示|触及.{0,12}终止上市"
    r"|\*ST|_ST|ST[^A-Za-z]",
    re.I,
)
_ANNOUNCEMENT_MARKER = re.compile(
    r"公告|证券代码|股票代码|证券简称|本公司董事会|公司股票|股票交易|股份有限公司",
    re.I,
)

# 兜底正则：舆情特征
_SENTIMENT_FALLBACK_KEYWORDS = ("舆情", "负面", "危机", "公关", "媒体", "社交")

_CLASSIFICATION_PROMPT_TEMPLATE = """
你是一个专业的中国资本市场文档分类专家。请阅读文件名和文档头部片段，并将其严格归入以下四个类别之一：

1. "capital_market_laws_regulations" (资本市场法律法规大类): 一切法律法规与监管规则材料的统一大类，不再区分子类。包括：法律、行政法规与司法解释（如《证券法》《公司法》）；部门规章与规范性文件（如证监会《保荐业务管理办法》《信息披露管理办法》）；证券交易场所与行业自律规则（如《上交所股票上市规则》《交易规则》）；监管问答、业务指南与监管口径；规则制定、修订、废止与过渡安排（含征求意见稿）；行政执法、自律监管与纪律处分案例；证券民事责任与司法裁判案例。
2. "company_sentiment" (公司舆情事件类): 如公司舆情分析报告、负面新闻事件、社交媒体舆情、危机公关案例等。特征是涉及上市公司舆情、媒体报道、投资者情绪、危机应对、舆情风险评估等内容。
3. "risk_event" (上市公司风险事件公告类): 如 ST、*ST、退市风险警示、其他风险警示、终止上市、股票交易异常波动、停复牌、申请撤销风险警示等上市公司正式公告。该类别是公司发布的正式风险公告，不是媒体舆情报道，也不是完整的法律法规原文。
4. "investment_research_advisory" (投研投顾与投资者教育类): 如证券研究报告、公司或行业研究、投资策略、盈利预测与估值分析、投资顾问与资产配置材料、投资者适当性材料、投资者教育文章、投资者调查报告及权益保护案例。该类别不是上市公司正式风险公告，也不是完整的法律法规原文。

文件名：{file_name}

文档片段：
\"\"\"
{text_sample}
\"\"\"

请严格以 JSON 格式输出，只能包含一个键 "category"，其值为上述四个英文类别代号之一。不要输出任何解释说明。
例如: {{"category": "capital_market_laws_regulations"}}
"""


def _regex_fallback(routing_sample: str) -> str:
    """LLM 异常或网络失败时的正则回退（照搬原脚本兜底顺序）。"""
    if _INVESTMENT_RESEARCH_MARKER.search(routing_sample):
        return "investment_research_advisory"
    if _RISK_EVENT_KEYWORD.search(routing_sample) and _ANNOUNCEMENT_MARKER.search(routing_sample):
        return "risk_event"
    sample_upper = routing_sample.upper()
    if any(kw in sample_upper or kw in routing_sample for kw in _SENTIMENT_FALLBACK_KEYWORDS):
        return "company_sentiment"
    # 所有法律法规材料（法律、规章、自律规则、监管问答、执法与司法案例等）统一路由
    return "capital_market_laws_regulations"


async def classify_document(full_text: str, file_name: str = "") -> str:
    """对文档进行四分类，返回 IntelliData 类别 ID。"""
    # 截取文件头部：法规的性质、发文机关和总则通常在最前面
    text_sample = full_text[:1500]
    routing_sample = f"{file_name}\n{text_sample}"

    if _INVESTMENT_RESEARCH_MARKER.search(routing_sample):
        logger.info("命中投研投顾或投资者教育材料特征，直接路由至 [investment_research_advisory]")
        return "investment_research_advisory"

    if _RISK_EVENT_KEYWORD.search(routing_sample) and _ANNOUNCEMENT_MARKER.search(routing_sample):
        logger.info("命中上市公司风险事件公告特征，直接路由至 [risk_event]")
        return "risk_event"

    prompt = _CLASSIFICATION_PROMPT_TEMPLATE.format(
        file_name=file_name, text_sample=text_sample
    )

    try:
        # 调用速度最快的小模型（qwen-turbo 在 llm_client 内重映射为 settings.LLM_MODEL）
        result_text = await call_llm(
            prompt,
            model_override="qwen-turbo",
            system_prompt_override="You are a professional classification expert. Output only strict JSON.",
        )
        cleaned = result_text.replace("```json", "").replace("```", "").strip()
        result = json.loads(cleaned)
        category = result.get("category", "")
        if category in VALID_CATEGORIES:
            return category
        logger.warning("LLM 分类返回未知类别 %r，使用正则回退", category)
    except Exception as exc:  # noqa: BLE001 — 分类失败走兜底，不中断流水线
        logger.warning("LLM 智能分类解析失败，将使用正则回退。错误: %s", exc)

    return _regex_fallback(routing_sample)


def category_to_domain(category: str) -> str:
    """IntelliData 类别 → WindEye 域 key；未知类别回退到法律法规域。"""
    return CATEGORY_TO_DOMAIN.get(category, "regulation")
