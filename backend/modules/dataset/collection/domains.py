"""数据集四域注册表 — 目录、后缀白名单、爬虫映射的唯一事实源.

四个数据域（多领域数据采集页面）：
    news_sentiment     新闻舆情   — 新浪财经爬虫 + 手动导入
    risk_event         风险事件   — 巨潮资讯网爬虫 + 手动导入
    research_advisory  投研投顾   — invest_corpus_crawler + 手动导入
    regulation         法律法规   — 仅手动导入

源文件目录统一位于 ``backend/data/dataset_sources/<domain>/``，
与 KG 管线专用的 ``DATA_SOURCE_CONFIGS`` 体系相互独立。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# backend/data/dataset_sources/（本文件位于 backend/modules/dataset/collection/）
_DATASET_ROOT_DEFAULT = Path(__file__).resolve().parents[3] / "data" / "dataset_sources"
DATASET_ROOT = Path(os.getenv("WINDEYE_DATASET_ROOT") or _DATASET_ROOT_DEFAULT)


@dataclass(frozen=True)
class DomainSpec:
    """一个数据域的静态描述。"""

    key: str
    label: str
    description: str
    crawler_key: str | None        # "sina" | "cninfo" | "invest" | None（不支持爬虫）
    crawler_label: str             # 爬虫中文名（UI 展示）
    crawler_note: str              # 爬虫行为说明（UI 展示）
    stage_label: str               # 子阶段名词：关键词 / 数据来源
    allowed_suffixes: frozenset[str]
    default_timeout_seconds: int   # 单子阶段默认超时（0 = 不适用）


DOMAINS: dict[str, DomainSpec] = {
    "news_sentiment": DomainSpec(
        key="news_sentiment",
        label="新闻舆情",
        description="上市公司新闻舆情正文。按关键词与日期范围检索新浪财经滚动新闻，"
                    "逐篇提取正文保存为 UTF-8 TXT，并生成 CSV 索引与风险事件粗分类。",
        crawler_key="sina",
        crawler_label="新浪财经",
        crawler_note="滚动新闻接口分页检索 → 打开文章页提取正文 → 保存 TXT + 新闻索引.csv。"
                     "受接口限速影响，每篇新闻间隔 1~2.2 秒。",
        stage_label="关键词",
        allowed_suffixes=frozenset({".pdf", ".txt", ".md", ".docx"}),
        default_timeout_seconds=1800,
    ),
    "risk_event": DomainSpec(
        key="risk_event",
        label="风险事件",
        description="监管问询/纪律处分类公告。复用事理知识图谱风险特征层爬虫，"
                    "Selenium 浏览器化采集上交所/深交所/北交所/证监会公告 PDF。",
        crawler_key="risk_event_exchange",
        crawler_label="交易所公告（上交所/深交所/北交所/证监会）",
        crawler_note="Selenium 浏览器化采集（绕过站点反爬），按交易所来源逐个采集；"
                     "产物 PDF 落入 dataset_sources/risk_event/。",
        stage_label="数据来源",
        allowed_suffixes=frozenset({".pdf"}),
        default_timeout_seconds=3600,
    ),
    "research_advisory": DomainSpec(
        key="research_advisory",
        label="投研投顾",
        description="投研投顾语料。抓取交易所/证监会研究报告与投资者教育页面，"
                    "正文入 corpus.jsonl、原始 PDF 存 raw_files/，支持断点续爬。",
        crawler_key="invest",
        crawler_label="投研语料爬虫",
        crawler_note="按来源站点深度抓取（默认尊重 robots.txt），抽取文本入 corpus.jsonl，"
                     "PDF 原件存 raw_files/。已抓取的 URL 不会重复抓取。",
        stage_label="数据来源",
        allowed_suffixes=frozenset({".pdf", ".txt", ".md", ".docx"}),
        default_timeout_seconds=7200,
    ),
    "regulation": DomainSpec(
        key="regulation",
        label="法律法规",
        description="法律法规与监管制度文件。仅支持手动导入，不做网络采集。",
        crawler_key=None,
        crawler_label="",
        crawler_note="",
        stage_label="",
        allowed_suffixes=frozenset({".pdf", ".docx", ".txt", ".md"}),
        default_timeout_seconds=0,
    ),
}


def validate_domain(key: str) -> DomainSpec:
    """返回域描述；未知域抛 ValueError。"""
    spec = DOMAINS.get(key)
    if spec is None:
        raise ValueError(f"未知数据域 '{key}'. 可用: {sorted(DOMAINS.keys())}")
    return spec


def get_domain_dir(key: str) -> Path:
    """返回域源文件目录（自动创建），如 backend/data/dataset_sources/risk_event/."""
    validate_domain(key)
    domain_dir = DATASET_ROOT / key
    domain_dir.mkdir(parents=True, exist_ok=True)
    return domain_dir


def domain_overview() -> list[dict]:
    """四域元数据（不含文件统计，统计由 file_store.scan_domain_files 补充）。"""
    return [
        {
            "key": spec.key,
            "label": spec.label,
            "description": spec.description,
            "hasCrawler": spec.crawler_key is not None,
            "crawlerKey": spec.crawler_key or "",
            "crawlerLabel": spec.crawler_label,
            "crawlerNote": spec.crawler_note,
            "stageLabel": spec.stage_label,
            "allowedSuffixes": sorted(spec.allowed_suffixes),
            "defaultTimeoutSeconds": spec.default_timeout_seconds,
            "storagePath": str((DATASET_ROOT / spec.key).resolve()),
        }
        for spec in DOMAINS.values()
    ]
