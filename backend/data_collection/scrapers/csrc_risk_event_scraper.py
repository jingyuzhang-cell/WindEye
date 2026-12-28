"""Independent CSRC (China Securities Regulatory Commission) risk-event scraper.

Targets the administrative penalty decision (行政处罚决定书) list published under
the CSRC 政府信息公开 "主动公开" channel:

    https://www.csrc.gov.cn/csrc/c101971/zfxxgk_zdgk.shtml?channelid=17d5ff2fe43e488dba825807ae40d63f

List data is loaded through the JSON search endpoint (captured from the live
page's network traffic):

    GET https://www.csrc.gov.cn/searchList/{channelId}
        ?_isAgg=true&_isJson=true&_pageSize=20&_template=index
        &_rangeTimeGte=YYYY-MM-DD&_channelName=&page=N

Response JSON: ``data.total``, ``data.results[]`` with ``title``, ``url``
(``//www.csrc.gov.cn/csrc/c10xxxx/cNNNNNNN/content.shtml``),
``publishedTimeStr`` ("2026-07-31 15:52:00") and ``domainMetaList`` metadata.

The full decision text is embedded in each content page inside
``<div class="detail-news">`` — there are no PDF attachments.  We save the
plain text of every decision as a ``.txt`` file under
``data/risk_events/csrc``.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.parse
from datetime import datetime

import requests
from bs4 import BeautifulSoup

from .risk_event_scraper import DATA_DIR, _is_cancelled, _report_progress

logger = logging.getLogger(__name__)

# 主动公开 → 行政处罚决定 channel id（页面 URL 参数 / hidden input 里两个值均可）
CSRC_CHANNEL_ID = "17d5ff2fe43e488dba825807ae40d63f"
CSRC_SEARCH_URL = "https://www.csrc.gov.cn/searchList/{channel_id}"
CSRC_PAGE_BASE = "https://www.csrc.gov.cn/csrc/c101971/zfxxgk_zdgk.shtml"
CSRC_SITE = "https://www.csrc.gov.cn"

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Referer": CSRC_PAGE_BASE,
}

_SESSION = requests.Session()
_SESSION.headers.update(_HEADERS)


def _fetch_json(url: str, retries: int = 3, timeout: int = 30) -> dict | None:
    """GET a JSON endpoint with retries; returns parsed dict or None."""
    for attempt in range(1, retries + 1):
        try:
            resp = _SESSION.get(url, timeout=timeout)
            if resp.status_code == 200:
                return resp.json()
            logger.warning("[CSRC] HTTP %d on attempt %d: %s", resp.status_code, attempt, url[:120])
        except Exception as exc:
            logger.warning("[CSRC] fetch failed (attempt %d): %s", attempt, exc)
        if attempt < retries:
            time.sleep(2 * attempt)
    return None


def _fetch_page(url: str, retries: int = 3, timeout: int = 30) -> str | None:
    """GET an HTML page with retries; returns text or None."""
    for attempt in range(1, retries + 1):
        try:
            resp = _SESSION.get(url, timeout=timeout)
            if resp.status_code == 200:
                resp.encoding = resp.apparent_encoding or "utf-8"
                return resp.text
            logger.warning("[CSRC] page HTTP %d on attempt %d: %s", resp.status_code, attempt, url[:120])
        except Exception as exc:
            logger.warning("[CSRC] page fetch failed (attempt %d): %s", attempt, exc)
        if attempt < retries:
            time.sleep(2 * attempt)
    return None


def _fetch_list_page(
    channel_id: str,
    page: int,
    page_size: int = 20,
) -> dict | None:
    """Fetch one page of the searchList JSON endpoint.

    Note: the live site's ``_rangeTimeGte`` server-side filter is unreliable
    (it returns out-of-order, partial result sets and 500s on some formats),
    so the scraper always requests the full chronological list and applies
    date filtering locally.
    """
    params = {
        "_isAgg": "true",
        "_isJson": "true",
        "_pageSize": str(page_size),
        "_template": "index",
        "_rangeTimeGte": "",
        "_channelName": "",
        "page": str(page),
    }
    url = CSRC_SEARCH_URL.format(channel_id=channel_id) + "?" + urllib.parse.urlencode(params)
    return _fetch_json(url)


def _extract_doc_no(text: str) -> str:
    """Extract a document number like 〔2026〕33号 from decision text."""
    if not text:
        return ""
    patterns = [
        r"〔\s*(\d{4})\s*〕\s*(\d+)\s*号",
        r"\[(\d{4})\]\s*(\d+)\s*号",
        r"处罚字\s*[\〔\[]\s*(\d{4})\s*[\〕\]]\s*(\d+)\s*号",
        r"(\d{4})\s*年?\s*第\s*(\d+)\s*号",
    ]
    for pat in patterns:
        m = re.search(pat, text)
        if m:
            return f"〔{m.group(1)}〕{m.group(2)}号"
    return ""


def _safe_filename(text: str, max_len: int = 80) -> str:
    """Sanitise a string for use as a file name."""
    text = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", str(text or "")).strip(" ._")
    return text[:max_len] or "untitled"


def _scrape_csrc(config: dict, save_dir: str) -> dict:
    channel_id = str(config.get("channel_id") or CSRC_CHANNEL_ID)
    max_pages = max(int(config.get("max_pages", 0) or 0), 0)
    max_files = max(int(config.get("max_files", 0) or 0), 0)
    date_start = str(config.get("date_start") or "").strip()
    date_end = str(config.get("date_end") or "").strip()
    keywords = [str(k).strip() for k in (config.get("keywords") or []) if str(k).strip()]
    progress_cb = config.get("progress_callback")

    # Server-side _rangeTimeGte is unreliable; filter strictly on the client.
    # The list is served in stable reverse-chronological order, so once a page
    # contains only records older than date_start we can stop paginating.
    gte = date_start[:10] if date_start else ""
    lte = date_end[:10] if date_end else ""

    matched: list[dict] = []
    saved_files: list[dict] = []
    downloaded = 0
    existing = 0

    page = 1
    total = 0
    pages_exhausted = False
    while True:
        if _is_cancelled(config):
            logger.warning("[CSRC] Cancelled before page %d", page)
            break
        if max_pages and page > max_pages:
            logger.warning("[CSRC] Reached max_pages=%d", max_pages)
            # 页数上限停止且列表仍有更多数据 → 提示扩大页数
            if total and (max_pages * 20) < total:
                pages_exhausted = True
            break

        data = _fetch_list_page(channel_id, page, page_size=20)
        if not data:
            logger.warning("[CSRC] List page %d fetch failed; stopping", page)
            break
        body = data.get("data") or {}
        total = int(body.get("total") or 0)
        results = body.get("results") or []
        logger.warning("[CSRC] Page %d: %d items (total=%d)", page, len(results), total)
        if not results:
            break

        older_than_start = 0
        for item in results:
            if _is_cancelled(config):
                break
            title = str(item.get("title") or "").strip()
            raw_url = str(item.get("url") or "").strip()
            published = str(item.get("publishedTimeStr") or item.get("publishedTime") or "").strip()
            if raw_url.startswith("//"):
                detail_url = "https:" + raw_url
            elif raw_url.startswith("/"):
                detail_url = CSRC_SITE + raw_url
            else:
                detail_url = raw_url
            if not detail_url or not detail_url.startswith("http"):
                continue

            # Keyword filter on title
            if keywords and not any(k in title for k in keywords):
                continue

            pub_date = published[:10]
            # Strict client-side date window
            if gte and pub_date and pub_date < gte:
                older_than_start += 1
                continue
            if lte and pub_date and pub_date > lte:
                continue
            if gte and not pub_date:
                # Unknown date: keep it
                pass

            matched.append({"title": title, "url": detail_url, "published": published})

            if max_files and downloaded >= max_files:
                break

            # Download the content page and save decision text
            html = _fetch_page(detail_url)
            if not html:
                logger.warning("[CSRC] Detail page failed: %s", detail_url)
                continue

            text, doc_no = _extract_detail(html)
            if not text:
                logger.warning("[CSRC] Empty body for %s", detail_url)
                continue

            date_part = published[:10] or "nodate"
            label = doc_no or f"item{len(saved_files) + 1:04d}"
            fname = f"{date_part}_{_safe_filename(label)}_{_safe_filename(title, 40)}.txt"
            target = os.path.join(save_dir, fname)
            if os.path.isfile(target):
                existing += 1
                continue

            with open(target, "w", encoding="utf-8") as fh:
                fh.write(f"标题: {title}\n")
                fh.write(f"来源: 中国证监会\n")
                fh.write(f"网址: {detail_url}\n")
                fh.write(f"发布时间: {published}\n")
                if doc_no:
                    fh.write(f"文号: {doc_no}\n")
                fh.write("\n" + text + "\n")

            downloaded += 1
            saved_files.append({
                "source": "csrc",
                "sourceLabel": "证监会",
                "fileName": fname,
                "savedName": fname,
                "filePath": os.path.abspath(target),
                "sizeBytes": os.path.getsize(target),
                "collectedAt": datetime.now().isoformat(),
                "validPdf": False,
            })
            _report_progress(progress_cb, downloaded, max_files or total or len(matched), save_dir, fname)
            logger.warning("[CSRC] Saved (%d): %s", downloaded, fname[:70])

            if max_files and downloaded >= max_files:
                break
            time.sleep(0.3)

        if _is_cancelled(config):
            break
        if max_files and downloaded >= max_files:
            break
        # Entire page is older than date_start: list is reverse-chronological, stop.
        if gte and results and older_than_start >= len(results):
            logger.warning("[CSRC] Page %d fully older than date_start %s; stopping", page, gte)
            break
        # Stop if we fetched the last page
        if len(results) < 20 or (total and page * 20 >= total):
            break
        page += 1
        time.sleep(0.5)

    result = {
        "source": "csrc",
        "sourceLabel": "证监会",
        "files_downloaded": downloaded,
        "records": downloaded,
        "save_dir": save_dir,
        "files": saved_files,
        "valid_pdf_count": 0,
        "matched_files": len(matched),
        "existing_files_skipped": existing,
        "mode": "api",
        "total_available": total,
        "pages_exhausted": pages_exhausted,
    }
    logger.warning("[CSRC] Done: matched=%d downloaded=%d existing=%d total=%d",
                   len(matched), downloaded, existing, total)
    return result


def _extract_detail(html: str) -> tuple[str, str]:
    """Extract plain text and document number from a content.shtml page."""
    soup = BeautifulSoup(html, "html.parser")
    # Remove scripts/styles
    for tag in soup(["script", "style"]):
        tag.decompose()

    detail = soup.find("div", class_="detail-news")
    if detail is None:
        # Fallback: the first .content container
        detail = soup.find("div", class_="content")

    if detail is None:
        return "", ""

    # Separate lines for block elements so paragraphs survive
    text = detail.get_text("\n", strip=False)
    text = re.sub(r"[ \t\u3000]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    text = text.strip()

    doc_no = _extract_doc_no(text)
    return text, doc_no


def run(config: dict) -> dict:
    """Run the CSRC scraper and save decisions under data/risk_events/csrc."""
    save_dir = os.path.join(DATA_DIR, "risk_events", "csrc")
    os.makedirs(save_dir, exist_ok=True)

    logger.warning("[CSRC] Starting scrape (channel=%s, max_pages=%s, max_files=%s)",
                   config.get("channel_id") or CSRC_CHANNEL_ID,
                   config.get("max_pages", 0), config.get("max_files", 0))
    try:
        return _scrape_csrc(config, save_dir)
    except Exception as exc:
        logger.exception("[CSRC] Scrape crashed: %s", exc)
        return {
            "source": "csrc",
            "sourceLabel": "证监会",
            "files_downloaded": 0,
            "records": 0,
            "save_dir": save_dir,
            "files": [],
            "valid_pdf_count": 0,
            "error": str(exc),
            "mode": "api",
        }
