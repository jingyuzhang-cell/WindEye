# -*- coding: UTF-8 -*-
"""巨潮资讯网 — 风险提示公告批量检索与 PDF 下载（服务化收编版）.

来源脚本：巨潮资讯_风险提示批量下载.py（用户提供）。改造点：
- 模块常量 → ``run_cninfo_scraper(config)`` 参数
- print → ``progress_callback`` 回调（下载成功附带 ``{"file": ...}`` 载荷）
- 增加取消检查点（每个关键词 / 时间窗 / 页 / 下载前）
- 返回统一结果 dict，由 DatasetCrawlService 转换为 SSE 事件

原样保留的原始逻辑：
- requests Retry 有限重试（429/5xx，backoff 1.0）
- 随机限速（查询后 / 下载后）
- 标题严格过滤 STRICT_TITLE_FILTER
- 公告 ID 去重 + 分页签名重复检测
- .part 临时文件原子落盘 + %PDF 魔数校验
- 每处理一份 PDF 后重写一次 CSV 索引（utf-8-sig）

progress_callback 载荷约定（与服务层桥接）：
- ``{"file": {"fileName", "filePath", "sizeBytes", "isExisting"}}`` → 文件事件
- ``{"message", "page", "totalPages", "scanned", "matched", "downloaded",
   "skipped", "failed"}`` → 进度事件（累计值）
"""

from __future__ import annotations

import csv
import html
import random
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# ── 接口地址（固定） ──────────────────────────────────────────────────

SEARCH_API = "https://www.cninfo.com.cn/new/fulltextSearch/full"
PDF_BASE = "https://static.cninfo.com.cn/"

# ── 默认参数（可被 config 覆盖） ──────────────────────────────────────

DEFAULT_KEYWORDS = ["风险提示"]
PAGE_SIZE = 30
DEFAULT_WINDOW_DAYS = 90
DEFAULT_MAX_PAGES_PER_WINDOW = 100
REQUEST_TIMEOUT = 30
QUERY_DELAY_RANGE = (1.2, 2.4)
DOWNLOAD_DELAY_RANGE = (0.8, 1.8)
STRICT_TITLE_FILTER = True
SKIP_EXISTING = True

INDEX_CSV_NAME = "公告索引.csv"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": "https://www.cninfo.com.cn/new/fulltextSearch",
}


class CrawlCancelledError(RuntimeError):
    """取消检查点触发时抛出（内部使用）。"""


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


def clean_html_text(text: str) -> str:
    """去除搜索结果标题中的 <em> 等 HTML 标签，并反转义实体。"""
    text = html.unescape(text or "")
    text = re.sub(r"<[^>]+>", "", text)
    return " ".join(text.split()).strip()


def safe_filename(text: str, max_len: int = 170) -> str:
    """清理 Windows/macOS/Linux 中不适合作为文件名的字符。"""
    text = clean_html_text(text)
    text = re.sub(r'[\\/:*?"<>|\r\n\t]', "_", text)
    text = re.sub(r"\s+", " ", text).strip(" .")
    text = re.sub(r"_+", "_", text)

    if not text:
        text = "untitled"

    if len(text) > max_len:
        text = text[:max_len].rstrip(" ._")

    return text


def parse_date(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def date_windows(start: date, end: date, window_days: int) -> Iterable[Tuple[date, date]]:
    """把大日期区间拆成小区间，减少单次查询结果过多带来的分页限制风险。"""
    current = start
    while current <= end:
        window_end = min(current + timedelta(days=window_days - 1), end)
        yield current, window_end
        current = window_end + timedelta(days=1)


def announcement_date(timestamp_ms) -> str:
    """把巨潮 announcementTime（毫秒时间戳）转换成中国时区日期。"""
    try:
        ts = int(timestamp_ms) / 1000
        china_tz = timezone(timedelta(hours=8))
        return datetime.fromtimestamp(ts, tz=timezone.utc).astimezone(china_tz).date().isoformat()
    except Exception:
        return ""


def make_pdf_url(adjunct_url: str) -> str:
    """将 adjunctUrl 转换为完整 PDF URL。"""
    adjunct_url = (adjunct_url or "").strip()
    if adjunct_url.startswith("http://") or adjunct_url.startswith("https://"):
        return adjunct_url
    return PDF_BASE.rstrip("/") + "/" + adjunct_url.lstrip("/")


def query_page(
    session: requests.Session,
    keyword: str,
    start_date: date,
    end_date: date,
    page_num: int,
) -> Dict:
    """查询一页公告（巨潮全文检索接口，返回 JSON）。"""
    params = {
        "searchkey": keyword,
        "sdate": start_date.isoformat(),
        "edate": end_date.isoformat(),
        "isfulltext": "false",
        "sortName": "pubdate",
        "sortType": "desc",
        "pageNum": page_num,
        "pageSize": PAGE_SIZE,
        "type": "",
    }

    response = session.get(
        SEARCH_API,
        params=params,
        timeout=REQUEST_TIMEOUT,
    )
    response.raise_for_status()

    content_type = (response.headers.get("Content-Type") or "").lower()

    try:
        data = response.json()
    except Exception as exc:
        preview = response.text[:300].replace("\n", " ")
        raise RuntimeError(
            "公告查询接口没有返回可解析的 JSON。"
            f"\nHTTP Content-Type: {content_type}"
            f"\n响应开头: {preview}"
        ) from exc

    if not isinstance(data, dict):
        raise RuntimeError(f"公告查询接口返回了意外的数据类型: {type(data).__name__}")

    return data


def title_matches(title: str, keyword: str) -> bool:
    if not STRICT_TITLE_FILTER:
        return True
    return keyword in title


def build_local_filename(ann: Dict) -> str:
    """文件名格式：日期_股票代码_公司简称_公告标题_公告ID.pdf（ID 减少重名覆盖）。"""
    title = clean_html_text(str(ann.get("announcementTitle") or ""))
    sec_code = clean_html_text(str(ann.get("secCode") or ""))
    sec_name = clean_html_text(str(ann.get("secName") or ""))
    ann_id = clean_html_text(str(ann.get("announcementId") or ""))
    pub_date = announcement_date(ann.get("announcementTime"))

    parts = [pub_date, sec_code, sec_name, title, ann_id]
    stem = "_".join(part for part in parts if part)
    return safe_filename(stem) + ".pdf"


def download_pdf(
    session: requests.Session,
    pdf_url: str,
    output_path: Path,
) -> str:
    """下载 PDF。返回 downloaded（新下载）或 existing（文件已存在）。"""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if SKIP_EXISTING and output_path.exists() and output_path.stat().st_size > 0:
        return "existing"

    temp_path = output_path.with_suffix(output_path.suffix + ".part")

    with session.get(
        pdf_url,
        stream=True,
        timeout=REQUEST_TIMEOUT,
        headers={
            "Referer": "https://www.cninfo.com.cn/",
            "Accept": "application/pdf,*/*",
        },
    ) as response:
        response.raise_for_status()

        content_type = (response.headers.get("Content-Type") or "").lower()

        iterator = response.iter_content(chunk_size=64 * 1024)
        first_chunk = next(iterator, b"")

        # 正常 PDF 文件头应为 %PDF-；以文件头为主要判断。
        if not first_chunk.startswith(b"%PDF"):
            preview = first_chunk[:120]
            raise RuntimeError(
                "返回内容不像 PDF，可能遇到访问限制、错误页或文件地址异常。"
                f" Content-Type={content_type!r}, first_bytes={preview!r}"
            )

        try:
            with open(temp_path, "wb") as f:
                f.write(first_chunk)
                for chunk in iterator:
                    if chunk:
                        f.write(chunk)

            temp_path.replace(output_path)
        except Exception:
            if temp_path.exists():
                temp_path.unlink(missing_ok=True)
            raise

    return "downloaded"


def write_index(index_csv: Path, rows: List[Dict]) -> None:
    """重写 CSV 索引（utf-8-sig，Excel 友好）。"""
    index_csv.parent.mkdir(parents=True, exist_ok=True)

    fields = [
        "keyword",
        "announcement_id",
        "sec_code",
        "sec_name",
        "announcement_date",
        "announcement_title",
        "pdf_url",
        "local_file",
        "status",
        "error",
    ]

    with open(index_csv, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _crawl_keyword(
    session: requests.Session,
    keyword: str,
    start: date,
    end: date,
    save_dir: Path,
    index_csv: Path,
    window_days: int,
    max_pages_per_window: int,
    seen_ids: Set[str],
    index_rows: List[Dict],
    files: List[Dict],
    totals: Dict[str, int],
    cancel_event: Optional[threading.Event],
    report: Callable,
) -> None:
    """爬取单个关键词（按时间窗口分页），取消时抛出 CrawlCancelledError。"""

    def _check_cancel() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise CrawlCancelledError()

    for win_start, win_end in date_windows(start, end, window_days):
        _check_cancel()

        previous_page_signature: Optional[Tuple[str, ...]] = None

        for page_num in range(1, max_pages_per_window + 1):
            _check_cancel()

            try:
                data = query_page(
                    session=session,
                    keyword=keyword,
                    start_date=win_start,
                    end_date=win_end,
                    page_num=page_num,
                )
            except Exception as exc:
                report(f"[查询失败] {keyword} 第 {page_num} 页: {exc}", page=page_num)
                break

            announcements = data.get("announcements") or []
            total_records = data.get("totalRecordNum", data.get("totalAnnouncement", "?"))

            if not announcements:
                break

            # 防止异常情况下接口忽略 pageNum，反复返回同一页。
            signature = tuple(
                str(item.get("announcementId") or item.get("adjunctUrl") or "")
                for item in announcements[:5]
            )
            if previous_page_signature is not None and signature == previous_page_signature:
                report(f"[停止] {keyword} 检测到分页结果重复，避免无限循环。", page=page_num)
                break
            previous_page_signature = signature

            report(
                f"[查询] {keyword} 第 {page_num} 页，返回 {len(announcements)} 条，"
                f"窗口总记录约 {total_records}",
                page=page_num,
                totalPages=max_pages_per_window,
            )

            for ann in announcements:
                _check_cancel()

                title = clean_html_text(str(ann.get("announcementTitle") or ""))
                ann_id = str(ann.get("announcementId") or "")
                adjunct_url = str(ann.get("adjunctUrl") or "")

                totals["scanned"] += 1

                if not title_matches(title, keyword):
                    continue

                # 优先公告 ID 去重；ID 缺失时退化为 URL。
                dedupe_key = ann_id or adjunct_url
                if not dedupe_key or dedupe_key in seen_ids:
                    continue
                seen_ids.add(dedupe_key)

                totals["matched"] += 1

                sec_code = clean_html_text(str(ann.get("secCode") or ""))
                sec_name = clean_html_text(str(ann.get("secName") or ""))
                pub_date = announcement_date(ann.get("announcementTime"))
                pdf_url = make_pdf_url(adjunct_url)
                local_name = build_local_filename(ann)
                output_path = save_dir / local_name

                report(f"[匹配] {pub_date} {sec_code} {sec_name} | {title}")

                row = {
                    "keyword": keyword,
                    "announcement_id": ann_id,
                    "sec_code": sec_code,
                    "sec_name": sec_name,
                    "announcement_date": pub_date,
                    "announcement_title": title,
                    "pdf_url": pdf_url,
                    "local_file": str(output_path),
                    "status": "",
                    "error": "",
                }

                try:
                    status = download_pdf(session, pdf_url, output_path)

                    if status == "downloaded":
                        totals["downloaded"] += 1
                        row["status"] = "downloaded"
                        files.append({
                            "fileName": local_name,
                            "filePath": str(output_path.resolve()),
                            "sizeBytes": output_path.stat().st_size,
                            "collectedAt": datetime.now(timezone.utc).isoformat(),
                        })
                        report(
                            f"[下载] {local_name}",
                            file={
                                "fileName": local_name,
                                "filePath": str(output_path.resolve()),
                                "sizeBytes": output_path.stat().st_size,
                                "isExisting": False,
                            },
                        )
                    else:
                        totals["skipped"] += 1
                        row["status"] = "existing"
                        report(f"[已有] {local_name}")

                except Exception as exc:
                    totals["failed"] += 1
                    row["status"] = "failed"
                    row["error"] = str(exc)
                    report(f"[失败] {pdf_url} -> {exc}")

                index_rows.append(row)

                # 每处理一份 PDF 后写一次索引，程序中途停止也尽量保留记录。
                write_index(index_csv, index_rows)

                time.sleep(random.uniform(*DOWNLOAD_DELAY_RANGE))

            # 当前页不足 PAGE_SIZE，通常说明已经到最后一页。
            if len(announcements) < PAGE_SIZE:
                break

            time.sleep(random.uniform(*QUERY_DELAY_RANGE))


def run_cninfo_scraper(config: dict) -> dict:
    """服务化入口：按 config 执行巨潮风险提示公告采集。

    config 键：
        keywords: list[str]        检索关键词（默认 ["风险提示"]）
        date_start: str            YYYY-MM-DD
        date_end: str              YYYY-MM-DD
        save_dir: str|Path         PDF 与索引 CSV 保存目录
        window_days: int           时间窗口天数（默认 90）
        max_pages_per_window: int  单窗口最大页数（默认 100）
        _cancel_event: threading.Event  取消信号
        progress_callback: callable     进度/文件回调

    返回（供服务层转换）：
        files_downloaded / matched_files / existing_files_skipped / failed /
        cancelled / error / save_dir / index_csv / files / mode
    """
    keywords = [k for k in (config.get("keywords") or DEFAULT_KEYWORDS) if str(k).strip()]
    if not keywords:
        keywords = list(DEFAULT_KEYWORDS)

    date_start = config.get("date_start") or ""
    date_end = config.get("date_end") or ""
    start = parse_date(date_start) if date_start else date.today() - timedelta(days=7)
    end = parse_date(date_end) if date_end else date.today()
    if start > end:
        raise ValueError(f"date_start 不能晚于 date_end: {start} > {end}")

    save_dir = Path(config.get("save_dir") or Path.cwd() / "cninfo_data")
    save_dir.mkdir(parents=True, exist_ok=True)
    index_csv = save_dir / INDEX_CSV_NAME

    window_days = int(config.get("window_days") or DEFAULT_WINDOW_DAYS)
    max_pages_per_window = int(config.get("max_pages_per_window") or DEFAULT_MAX_PAGES_PER_WINDOW)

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

    seen_ids: Set[str] = set()
    index_rows: List[Dict] = []
    files: List[Dict] = []

    session = build_session()

    cancelled = False
    error: Optional[str] = None

    report(f"开始：关键词 {' / '.join(keywords)}，日期 {start} ~ {end}")

    try:
        for keyword in keywords:
            _crawl_keyword(
                session=session,
                keyword=keyword,
                start=start,
                end=end,
                save_dir=save_dir,
                index_csv=index_csv,
                window_days=window_days,
                max_pages_per_window=max_pages_per_window,
                seen_ids=seen_ids,
                index_rows=index_rows,
                files=files,
                totals=totals,
                cancel_event=cancel_event,
                report=report,
            )
    except CrawlCancelledError:
        cancelled = True
        report("已取消（检查点退出，已完成的下载与索引已保留）")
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
        "mode": "cninfo",
    }
