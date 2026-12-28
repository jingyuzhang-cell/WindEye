# -*- coding: UTF-8 -*-
"""新浪财经 — 新闻舆情正文批量检索与 TXT 下载（服务化收编版）.

来源脚本：新浪财经_新闻舆情正文批量下载.py（用户提供）。改造点：
- 模块常量 → ``run_sina_news_scraper(config)`` 参数
- print → ``progress_callback`` 回调（正文保存成功附带 ``{"file": ...}`` 载荷）
- 增加取消检查点（每个关键词 / 页 / 文章前）
- 返回统一结果 dict，由 DatasetCrawlService 转换为 SSE 事件

原样保留的原始逻辑：
- 滚动新闻接口分页 + 日期范围筛选（整页早于 START_DATE 自动停止）
- 关键词二次过滤（STRICT_KEYWORD_FILTER）与公司二次过滤
- EVENT_RULES 16 类风险事件粗分类
- 多组 CSS 选择器回退提取正文，过滤"海量资讯"等杂项段落
- MIN_BODY_CHARS 正文长度校验、.part 原子落盘
- 每处理一篇新闻重写一次 CSV 索引（utf-8-sig）
- 目录结构：{save_dir}/正文/*.txt + {save_dir}/新闻索引.csv

progress_callback 载荷约定（与服务层桥接）：
- ``{"file": {"fileName", "filePath", "sizeBytes", "isExisting"}}`` → 文件事件
- ``{"message", "page", "totalPages", "scanned", "matched", "downloaded",
   "skipped", "failed"}`` → 进度事件（累计值）
"""

from __future__ import annotations

import csv
import hashlib
import html
import random
import re
import threading
import time
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

import requests
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


class CrawlCancelledError(RuntimeError):
    """取消检查点触发时抛出（内部使用）。"""


# ── 接口地址（固定） ──────────────────────────────────────────────────

ROLL_API = "https://feed.mix.sina.com.cn/api/roll/get"

# 财经频道：公开滚动接口常用 pageid=153, lid=2516。
PAGE_ID = 153
LID = 2516

# ── 默认参数（可被 config 覆盖） ──────────────────────────────────────

DEFAULT_KEYWORDS = [
    "亏损",
    "业绩预亏",
    "澄清",
    "传闻",
    "质疑",
    "举报",
    "虚假陈述",
    "实控人",
    "董事长",
    "高管",
]
DEFAULT_MAX_PAGES_PER_KEYWORD = 1
PAGE_SIZE = 10
REQUEST_TIMEOUT = 30
QUERY_DELAY_RANGE = (1.0, 2.0)
ARTICLE_DELAY_RANGE = (1.0, 2.2)
SKIP_EXISTING = True
MIN_BODY_CHARS = 80

TEXT_DIR_NAME = "正文"
INDEX_CSV_NAME = "新闻索引.csv"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/json,text/plain,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://finance.sina.com.cn/",
}


# 风险事件粗分类。顺序有意义：优先匹配更具体的类别。
EVENT_RULES: List[Tuple[str, Tuple[str, ...]]] = [
    ("财务造假/信披违规", ("财务造假", "造假", "虚假陈述", "信披违规", "信息披露违规")),
    ("监管调查/立案", ("立案调查", "立案", "调查", "证监会调查")),
    ("监管处罚", ("处罚", "行政处罚", "警示函", "监管函", "纪律处分", "公开谴责")),
    ("诉讼仲裁", ("诉讼", "仲裁", "被起诉")),
    ("执行/失信", ("被执行", "失信", "限制高消费", "冻结")),
    ("债务/违约", ("债务", "违约", "逾期", "兑付风险", "流动性风险")),
    ("业绩风险", ("亏损", "预亏", "业绩暴雷", "业绩下滑", "利润下降")),
    ("退市风险", ("退市", "ST", "*ST", "终止上市")),
    ("异常交易/核查", ("异常波动", "停牌核查", "核查")),
    ("传闻/澄清", ("传闻", "澄清", "不实报道", "媒体报道", "质疑")),
    ("高管/实控人风险", ("实控人", "实际控制人", "董事长", "高管", "董事", "监事")),
    ("股东减持/质押", ("减持", "质押", "股权冻结")),
    ("安全生产事故", ("安全事故", "生产事故", "事故", "火灾", "爆炸")),
    ("产品质量/召回", ("产品召回", "召回", "质量问题", "产品质量")),
    ("环保风险", ("环保处罚", "环境处罚", "环境违法", "污染")),
    ("数据/网络安全", ("数据泄露", "网络安全", "数据安全", "信息泄露")),
]


def build_session() -> requests.Session:
    """创建 requests.Session，并配置有限重试。"""
    session = requests.Session()
    session.headers.update(HEADERS)

    retry = Retry(
        total=4,
        connect=4,
        read=4,
        status=4,
        backoff_factor=1.0,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET"]),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry, pool_connections=4, pool_maxsize=4)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


def parse_date(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def clean_text(text: str) -> str:
    """HTML 反转义、压缩空白并去除首尾空格。"""
    text = html.unescape(text or "")
    text = re.sub(r"[​﻿]", "", text)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    text = re.sub(r"\r\n?", "\n", text)
    return text.strip()


def safe_filename(text: str, max_len: int = 150) -> str:
    """清理 Windows/macOS/Linux 不适合作为文件名的字符。"""
    text = clean_text(text)
    text = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    text = re.sub(r"_+", "_", text)
    if not text:
        text = "untitled"
    if len(text) > max_len:
        text = text[:max_len].rstrip(" ._")
    return text


def parse_sina_time(value) -> Optional[datetime]:
    """兼容新浪列表接口常见时间格式，返回中国时区 datetime；失败返回 None。"""
    if value is None or value == "":
        return None

    china_tz = timezone(timedelta(hours=8))
    s = str(value).strip()

    if re.fullmatch(r"\d{10,13}", s):
        try:
            ts = int(s)
            if len(s) >= 13:
                ts /= 1000
            return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(china_tz)
        except Exception:
            pass

    formats = (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y/%m/%d %H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y年%m月%d日 %H:%M",
        "%Y年%m月%d日 %H:%M:%S",
        "%Y-%m-%d",
    )
    for fmt in formats:
        try:
            dt = datetime.strptime(s, fmt)
            return dt.replace(tzinfo=china_tz)
        except ValueError:
            continue

    # 从较长字符串中截取日期时间。
    m = re.search(r"(20\d{2})[年/-](\d{1,2})[月/-](\d{1,2})日?\s*(\d{1,2})?:?(\d{1,2})?", s)
    if m:
        try:
            y, mo, d = map(int, m.group(1, 2, 3))
            hh = int(m.group(4) or 0)
            mm = int(m.group(5) or 0)
            return datetime(y, mo, d, hh, mm, tzinfo=china_tz)
        except Exception:
            pass

    return None


def query_roll_page(
    session: requests.Session,
    keyword: str,
    page_num: int,
) -> Dict:
    """查询新浪财经滚动新闻一页。"""
    params = {
        "pageid": PAGE_ID,
        "lid": LID,
        "k": keyword,
        "num": PAGE_SIZE,
        "page": page_num,
    }
    response = session.get(ROLL_API, params=params, timeout=REQUEST_TIMEOUT)
    response.raise_for_status()

    try:
        data = response.json()
    except Exception as exc:
        preview = response.text[:300].replace("\n", " ")
        raise RuntimeError(
            "新浪滚动新闻接口没有返回可解析 JSON。"
            f"\n响应开头: {preview}"
        ) from exc

    if not isinstance(data, dict):
        raise RuntimeError(f"滚动新闻接口返回意外数据类型: {type(data).__name__}")
    return data


def get_roll_items(data: Dict) -> List[Dict]:
    """从接口 JSON 中兼容性提取新闻列表。"""
    result = data.get("result") or {}
    items = result.get("data") or []
    return items if isinstance(items, list) else []


def item_url(item: Dict) -> str:
    """兼容不同字段名提取文章 URL。"""
    for key in ("url", "wapurl", "m_url", "link"):
        value = str(item.get(key) or "").strip()
        if value.startswith("http://") or value.startswith("https://"):
            return value
    return ""


def item_title(item: Dict) -> str:
    return clean_text(str(item.get("title") or item.get("stitle") or ""))


def item_time(item: Dict) -> Optional[datetime]:
    for key in ("ctime", "pubtime", "time", "date"):
        dt = parse_sina_time(item.get(key))
        if dt:
            return dt
    return None


def item_source(item: Dict) -> str:
    for key in ("media_name", "media", "source", "author"):
        value = clean_text(str(item.get(key) or ""))
        if value:
            return value
    return ""


def css_first_text(soup: BeautifulSoup, selectors: Iterable[str]) -> str:
    for selector in selectors:
        node = soup.select_one(selector)
        if node:
            value = clean_text(node.get_text(" ", strip=True))
            if value:
                return value
    return ""


def extract_article(session: requests.Session, url: str) -> Dict[str, str]:
    """打开新浪新闻文章页并提取元数据与正文（不保存 HTML）。"""
    response = session.get(url, timeout=REQUEST_TIMEOUT, headers={**HEADERS, "Referer": "https://finance.sina.com.cn/"})
    response.raise_for_status()

    # requests 在没有 charset 时有时会给出 ISO-8859-1；新浪财经当前正文通常为 UTF-8。
    if not response.encoding or response.encoding.lower() in ("iso-8859-1", "latin-1"):
        response.encoding = response.apparent_encoding or "utf-8"

    soup = BeautifulSoup(response.text, "html.parser")

    title = css_first_text(
        soup,
        (
            "h1.main-title",
            "h1#artibodyTitle",
            "h1.article-title",
            "h1",
        ),
    )

    pub_time = css_first_text(
        soup,
        (
            "span.date",
            "span#pub_date",
            ".date-source .date",
            ".article-header .time",
            ".time-source .time",
        ),
    )

    source = css_first_text(
        soup,
        (
            "a.source",
            "span.source",
            ".date-source a",
            ".source-ent",
            ".article-header .source",
        ),
    )

    # 新浪财经常见正文容器 #artibody；保留多个回退模板。
    body = None
    for selector in (
        "#artibody",
        "div.article",
        "div.article-body",
        "div.article-content",
        "div.main-content",
        "div#article",
    ):
        node = soup.select_one(selector)
        if node:
            body = node
            break

    if body is None:
        raise RuntimeError("未找到新闻正文容器，可能页面模板已变化。")

    # 去除正文容器中的脚本、样式、广告、二维码、相关推荐等常见杂项。
    for bad in body.select(
        "script, style, iframe, form, button, .appendQr_wrap, .article-editor, "
        ".recommend, .related, .otherContent, .img_wrapper .img_descr"
    ):
        bad.decompose()

    paragraphs: List[str] = []
    for p in body.find_all(["p", "div"], recursive=True):
        # div 中若还包含直接 p，通常是布局容器，避免重复提取。
        if p.name == "div" and p.find("p", recursive=False):
            continue
        text = clean_text(p.get_text(" ", strip=True))
        if not text:
            continue
        if text in paragraphs:
            continue
        if any(
            text.startswith(prefix)
            for prefix in (
                "海量资讯",
                "新浪财经APP",
                "责任编辑：",
                "责编：",
                "点击查看",
                "打开APP",
            )
        ):
            continue
        paragraphs.append(text)

    # 某些文章正文并非 p 标签，做一次回退。
    body_text = "\n\n".join(paragraphs).strip()
    if len(body_text) < MIN_BODY_CHARS:
        strings = []
        for s in body.stripped_strings:
            text = clean_text(str(s))
            if text and text not in strings:
                strings.append(text)
        body_text = "\n".join(strings).strip()

    if len(body_text) < MIN_BODY_CHARS:
        raise RuntimeError(f"正文过短，仅 {len(body_text)} 字符，可能抓取失败。")

    return {
        "title": title,
        "pub_time": pub_time,
        "source": source,
        "body": body_text,
    }


def keyword_matches(keyword: str, title: str, body: str, strict: bool) -> bool:
    if not strict or not keyword:
        return True
    text = f"{title}\n{body}".lower()
    return keyword.lower() in text


def matched_companies(
    title: str,
    body: str,
    company_keywords: List[str],
    scope: str,
) -> List[str]:
    """返回命中的用户指定公司关键词；列表为空时代表不启用公司过滤。"""
    if not company_keywords:
        return []

    haystack = title if scope == "title" else f"{title}\n{body}"

    lower = haystack.lower()
    return [kw for kw in company_keywords if kw.lower() in lower]


def classify_event(title: str, body: str) -> str:
    """按标题优先、正文辅助，对风险/舆情事件做粗粒度分类。"""
    title_lower = title.lower()
    body_lower = body.lower()

    for category, words in EVENT_RULES:
        if any(word.lower() in title_lower for word in words):
            return category
    for category, words in EVENT_RULES:
        if any(word.lower() in body_lower for word in words):
            return category
    return "其他舆情"


def build_news_id(item: Dict, url: str) -> str:
    for key in ("docid", "oid", "id", "newsid"):
        value = str(item.get(key) or "").strip()
        if value:
            return value
    return hashlib.sha1(url.encode("utf-8", errors="ignore")).hexdigest()[:16]


def build_local_filename(pub_dt: Optional[datetime], title: str, news_id: str) -> str:
    pub_date = pub_dt.date().isoformat() if pub_dt else "unknown-date"
    short_id = safe_filename(news_id, max_len=32)
    return f"{pub_date}_{safe_filename(title)}_{short_id}.txt"


def write_text_file(
    path: Path,
    title: str,
    pub_time: str,
    source: str,
    url: str,
    keyword: str,
    event_type: str,
    companies: List[str],
    body: str,
) -> str:
    """保存单篇新闻正文 TXT；返回 downloaded / existing。"""
    path.parent.mkdir(parents=True, exist_ok=True)

    if SKIP_EXISTING and path.exists() and path.stat().st_size > 0:
        return "existing"

    header = [
        f"标题：{title}",
        f"发布时间：{pub_time}",
        f"来源：{source}",
        f"检索关键词：{keyword}",
        f"事件类型：{event_type}",
        f"匹配公司：{' / '.join(companies)}" if companies else "匹配公司：",
        f"原文URL：{url}",
        "",
        "正文：",
        body.strip(),
        "",
    ]

    temp_path = path.with_suffix(path.suffix + ".part")
    try:
        temp_path.write_text("\n".join(header), encoding="utf-8")
        temp_path.replace(path)
    except Exception:
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)
        raise

    return "downloaded"


def write_index(index_csv: Path, rows: List[Dict]) -> None:
    index_csv.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "search_keyword",
        "event_type",
        "matched_companies",
        "news_id",
        "publish_time",
        "publish_date",
        "title",
        "source",
        "url",
        "local_txt",
        "body_chars",
        "status",
        "error",
    ]

    with open(index_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def normalize_pub_datetime(list_dt: Optional[datetime], article_time_text: str) -> Optional[datetime]:
    """列表接口时间优先；如果缺失则使用文章页时间。"""
    if list_dt:
        return list_dt
    return parse_sina_time(article_time_text)


def run_sina_news_scraper(config: dict) -> dict:
    """服务化入口：按 config 执行新浪财经新闻舆情采集。

    config 键：
        keywords: list[str]           检索关键词（默认见 DEFAULT_KEYWORDS）
        date_start / date_end: str    YYYY-MM-DD
        company_keywords: list[str]   公司二次过滤（空 = 不限公司）
        company_match_scope: str      "title" | "title_body"
        strict_keyword_filter: bool   文章标题+正文需含关键词（默认 True）
        save_dir: str|Path            输出根目录（正文/ 与 新闻索引.csv 之下）
        max_pages_per_keyword: int    每个关键词最多翻页数
        _cancel_event / progress_callback  同 cninfo

    返回键与 cninfo 对齐（save_dir 指向输出根目录，index_csv 为索引 CSV 路径）。
    """
    keywords = [k for k in (config.get("keywords") or []) if str(k).strip()]
    if not keywords:
        keywords = list(DEFAULT_KEYWORDS)

    date_start = config.get("date_start") or ""
    date_end = config.get("date_end") or ""
    start = parse_date(date_start) if date_start else date.today() - timedelta(days=7)
    end = parse_date(date_end) if date_end else date.today()
    if start > end:
        raise ValueError(f"date_start 不能晚于 date_end: {start} > {end}")

    company_keywords = [k for k in (config.get("company_keywords") or []) if str(k).strip()]
    company_match_scope = config.get("company_match_scope") or "title_body"
    if company_match_scope not in ("title", "title_body"):
        raise ValueError("company_match_scope 只能是 'title' 或 'title_body'")

    strict_keyword_filter = bool(config.get("strict_keyword_filter", True))

    save_dir = Path(config.get("save_dir") or Path.cwd() / "sina_news_data")
    save_dir.mkdir(parents=True, exist_ok=True)
    text_dir = save_dir / TEXT_DIR_NAME
    text_dir.mkdir(parents=True, exist_ok=True)
    index_csv = save_dir / INDEX_CSV_NAME

    max_pages_per_keyword = int(config.get("max_pages_per_keyword") or DEFAULT_MAX_PAGES_PER_KEYWORD)

    cancel_event = config.get("_cancel_event")
    progress_callback = config.get("progress_callback")

    totals = {"scanned": 0, "matched": 0, "downloaded": 0, "skipped": 0, "failed": 0}

    def report(message: str = "", **extra) -> None:
        if progress_callback is None:
            return
        payload: Dict = {"message": message}
        payload.update(totals)
        payload.update(extra)
        try:
            progress_callback(payload)
        except Exception:
            pass

    def _check_cancel() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise CrawlCancelledError()

    session = build_session()

    search_keywords = keywords if keywords else [""]
    seen_keys: Set[str] = set()
    index_rows: List[Dict] = []
    files: List[Dict] = []

    cancelled = False
    error: Optional[str] = None

    report(
        f"开始：关键词 {(' / '.join(keywords)) if keywords else '[全部财经滚动]'}，"
        f"日期 {start} ~ {end}"
    )

    try:
        for keyword in search_keywords:
            _check_cancel()
            label = keyword or "全部财经滚动"
            report(f"### 检索：{label}")

            previous_signature: Optional[Tuple[str, ...]] = None

            for page_num in range(1, max_pages_per_keyword + 1):
                _check_cancel()

                try:
                    data = query_roll_page(session, keyword, page_num)
                    items = get_roll_items(data)
                except Exception as exc:
                    report(f"[查询失败] {label} 第 {page_num} 页: {exc}", page=page_num)
                    break

                if not items:
                    break

                signature = tuple(
                    build_news_id(item, item_url(item))
                    for item in items[:5]
                )
                if previous_signature is not None and signature == previous_signature:
                    report(f"[停止] {label} 检测到分页结果重复，避免无限循环。", page=page_num)
                    break
                previous_signature = signature

                page_dates = [dt.date() for dt in (item_time(item) for item in items) if dt]
                report(f"[查询] {label} 第 {page_num} 页，返回 {len(items)} 条", page=page_num,
                       totalPages=max_pages_per_keyword)

                for item in items:
                    _check_cancel()

                    totals["scanned"] += 1

                    url = item_url(item)
                    list_title = item_title(item)
                    list_source = item_source(item)
                    list_dt = item_time(item)

                    if not url:
                        continue

                    # 先用列表时间做日期过滤，避免无意义打开文章页。
                    if list_dt and not (start <= list_dt.date() <= end):
                        continue

                    news_id = build_news_id(item, url)
                    dedupe_key = news_id or url
                    if dedupe_key in seen_keys:
                        continue
                    seen_keys.add(dedupe_key)

                    try:
                        article = extract_article(session, url)

                        title = article["title"] or list_title
                        source = article["source"] or list_source
                        body = article["body"]
                        pub_dt = normalize_pub_datetime(list_dt, article["pub_time"])

                        if not pub_dt:
                            raise RuntimeError("无法识别新闻发布时间，未保存。")
                        if not (start <= pub_dt.date() <= end):
                            continue

                        if not keyword_matches(keyword, title, body, strict_keyword_filter):
                            continue

                        companies = matched_companies(title, body, company_keywords, company_match_scope)
                        if company_keywords and not companies:
                            continue

                        totals["matched"] += 1
                        event_type = classify_event(title, body)
                        pub_time_str = pub_dt.strftime("%Y-%m-%d %H:%M:%S")

                        local_name = build_local_filename(pub_dt, title, news_id)
                        output_path = text_dir / local_name

                        report(f"[匹配] {pub_time_str} | {source or '未知来源'} | {event_type} | {title}")

                        status = write_text_file(
                            path=output_path,
                            title=title,
                            pub_time=pub_time_str,
                            source=source,
                            url=url,
                            keyword=keyword,
                            event_type=event_type,
                            companies=companies,
                            body=body,
                        )

                        if status == "downloaded":
                            totals["downloaded"] += 1
                            files.append({
                                "fileName": local_name,
                                "filePath": str(output_path.resolve()),
                                "sizeBytes": output_path.stat().st_size,
                                "collectedAt": datetime.now(timezone.utc).isoformat(),
                            })
                            report(
                                f"[正文] {local_name}",
                                file={
                                    "fileName": local_name,
                                    "filePath": str(output_path.resolve()),
                                    "sizeBytes": output_path.stat().st_size,
                                    "isExisting": False,
                                },
                            )
                        else:
                            totals["skipped"] += 1
                            report(f"[已有] {local_name}")

                        index_rows.append({
                            "search_keyword": keyword,
                            "event_type": event_type,
                            "matched_companies": " / ".join(companies),
                            "news_id": news_id,
                            "publish_time": pub_time_str,
                            "publish_date": pub_dt.date().isoformat(),
                            "title": title,
                            "source": source,
                            "url": url,
                            "local_txt": str(output_path),
                            "body_chars": len(body),
                            "status": status,
                            "error": "",
                        })

                    except Exception as exc:
                        totals["failed"] += 1
                        report(f"[失败] {url} -> {exc}")
                        index_rows.append({
                            "search_keyword": keyword,
                            "event_type": "",
                            "matched_companies": "",
                            "news_id": news_id,
                            "publish_time": list_dt.strftime("%Y-%m-%d %H:%M:%S") if list_dt else "",
                            "publish_date": list_dt.date().isoformat() if list_dt else "",
                            "title": list_title,
                            "source": list_source,
                            "url": url,
                            "local_txt": "",
                            "body_chars": "",
                            "status": "failed",
                            "error": str(exc),
                        })

                    write_index(index_csv, index_rows)
                    time.sleep(random.uniform(*ARTICLE_DELAY_RANGE))

                # 搜索结果按时间倒序时，一整页都早于 START_DATE 即可停止。
                # 如果该页存在无法解析时间的条目，则继续下一页，避免误停。
                if page_dates and len(page_dates) == len(items) and max(page_dates) < start:
                    report(f"[停止] 当前页全部早于起始日期 {start}。")
                    break

                if len(items) < PAGE_SIZE:
                    break

                time.sleep(random.uniform(*QUERY_DELAY_RANGE))

    except CrawlCancelledError:
        cancelled = True
        report("已取消（检查点退出，已完成的正文与索引已保留）")
    except Exception as exc:
        error = str(exc)
        report(f"[异常] {exc}")

    write_index(index_csv, index_rows)

    return {
        "files_downloaded": totals["downloaded"],
        "matched_files": totals["matched"],
        "existing_files_skipped": totals["skipped"],
        "failed": totals["failed"],
        "cancelled": cancelled,
        "error": error,
        "save_dir": str(save_dir.resolve()),
        "index_csv": str(index_csv.resolve()),
        "files": files,
        "mode": "sina_news",
    }
