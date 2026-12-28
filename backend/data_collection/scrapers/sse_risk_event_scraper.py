"""Independent Shanghai Stock Exchange risk-event scraper."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

from .risk_event_scraper import (
    DATA_DIR,
    _date_in_range,
    _download_pdf_with_browser_session,
    _is_cancelled,
    _normalize_date_value,
    _report_progress,
    _result,
)
from .utils import create_driver, download_pdf, find_with_fallback, is_valid_pdf, navigate_with_retry, safe_pdf_name

logger = logging.getLogger(__name__)
# 上交所监管信息公开 → 监管问询（review）官方 JSONP 查询接口（从 search_regulatoryInformation_2021.js 提取）
SSE_REVIEW_URL = "http://www.sse.com.cn/disclosure/credibility/review/"
SSE_QUERY_URL = "https://query.sse.com.cn/commonSoaQuery.do"
SSE_INQUIRIES_PARAMS = {
    "isPagination": "true",
    "pageHelp.pageSize": 25,
    "sqlId": "BS_KCB_GGLL_NEW",
    "siteId": 28,
    "channelId": "10743,10744,10012",  # 栏目编号：全部（监管问询）
    "type": "",          # 板块（""=全部, 4=主板, 0=科创板）
    "stockcode": "",     # 证券代码或简称
    "extGGDL": "",       # 监管问询类型（1=问询函, 2=年报问询/监管工作函, 3=重组问询函）
    "order": "createTime|desc,stockcode|asc",
}
SSE_RISK_LISTINGS = (
    "http://www.sse.com.cn/disclosure/credibility/review/",
)

# 监管措施 → 纪律处分（用户只收这四类，按此顺序依次爬取）
SSE_MEASURES_URL = "http://www.sse.com.cn/regulation/supervision/measures/"
DISCIPLINE_TYPES = ("通报批评", "公开谴责", "公开认定", "监管警示")
# 用户上传/已被处理过的文件目录（同名文件视为已采集，不再重复下载）
UPLOADED_DIR = os.path.join(DATA_DIR, "uploaded_docs")

# 表格行提取：证券代码/证券简称/监管类型/处理事由(含PDF)/涉及对象/处理日期
_EXTRACT_ROWS_JS = """
var rows = [];
var trs = document.querySelectorAll('table tbody tr');
for (var i = 0; i < trs.length; i++) {
    var tds = trs[i].querySelectorAll('td');
    if (tds.length < 6) continue;
    var link = trs[i].querySelector('a[href*=".pdf"]');
    rows.push({
        code: (tds[0].innerText || '').trim(),
        name: (tds[1].innerText || '').trim(),
        type: (tds[2].innerText || '').trim(),
        title: (tds[3].innerText || '').trim(),
        url: link ? link.href : '',
        date: (tds[5].innerText || '').trim()
    });
}
return rows;
"""

_SELECT_TYPE_JS = """
var selects = document.querySelectorAll('select.sse_selectpicker_req');
if (!selects || selects.length < 2) return false;
var sel = selects[1];
var target = arguments[0];
for (var i = 0; i < sel.options.length; i++) {
    if (sel.options[i].textContent.indexOf(target) === 0) {
        sel.value = sel.options[i].value;
        sel.dispatchEvent(new Event('change', {bubbles: true}));
        return sel.options[i].textContent;
    }
}
return false;
"""

_FIRST_ROW_TYPE_JS = """
var trs = document.querySelectorAll('table tbody tr');
if (!trs.length) return '';
var tds = trs[0].querySelectorAll('td');
return tds.length >= 3 ? (tds[2].innerText || '').trim() : '';
"""

_CLICK_NEXT_JS = """
var n = document.querySelector('li.next a');
if (!n) return false;
n.click();
return true;
"""


def _already_saved(save_dir: str, name: str) -> bool:
    """同名文件已在采集目录或上传目录（已上传/已处理）→ 视为已采集，不再下载。"""
    if os.path.isfile(os.path.join(save_dir, name)):
        return True
    return os.path.isfile(os.path.join(UPLOADED_DIR, name))

def _flatten_rows(value) -> list[dict]:
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return [row for item in value for row in _flatten_rows(item)]
    return []


def _is_risk_row(row: dict) -> bool:
    title = str(row.get("docTitle") or row.get("TITLE") or "")
    inquiry_type = str(row.get("extGGDL") or row.get("extWTFL") or "")
    if inquiry_type:
        # 监管问询类型非空（问询函/监管工作函等）即收
        return True
    # 类型为空时按标题关键词回退
    if any(keyword in title for keyword in ("问询", "函", "监管", "关注")):
        return True
    return bool(title)


def _download_doc(doc_url: str, target: str, headers: dict) -> bool:
    """直接下载非 PDF 附件（.doc/.docx），非空即成功。"""
    try:
        resp = requests.get(doc_url, headers=headers, timeout=30, stream=True)
        if resp.status_code != 200:
            return False
        with open(target, "wb") as f:
            for chunk in resp.iter_content(chunk_size=65536):
                if chunk:
                    f.write(chunk)
        return os.path.getsize(target) > 0
    except Exception as exc:
        logger.warning("download_doc failed url=%s: %s", doc_url, exc)
        return False


def _scrape_sse_api(config: dict, save_dir: str) -> dict | None:
    """Discover and download SSE PDFs through the official JSONP API."""
    logger.warning("[SSE:API] Starting API scrape...")
    max_pages = min(max(int(config.get("max_pages", 5) or 1), 1), 50)
    max_files = max(int(config.get("max_files", 0) or 0), 0)
    date_start = _normalize_date_value(config.get("date_start", ""))
    date_end = _normalize_date_value(config.get("date_end", ""))
    # 默认只查一次（stockcode 为空）；用户指定 keywords 时按代码/简称逐关键词查询
    requested_keywords = tuple(filter(None, config.get("keywords") or ())) or ("",)
    progress_cb = config.get("progress_callback")
    headers = {
        "Referer": SSE_REVIEW_URL,
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36",
    }
    session = requests.Session()
    seen_urls: set[str] = set()
    downloaded = matched = existing = 0
    first_request_failed = False
    # Collect matched PDF URLs for browser retry
    matched_urls: list[dict] = []

    for keyword_index, keyword in enumerate(requested_keywords):
        for page in range(1, max_pages + 1):
            if _is_cancelled(config):
                logger.warning("[SSE:API] Cancelled during API scrape")
                result = _result("sse", save_dir, 0)
                result.update({"matched_files": matched, "existing_files_skipped": existing, "mode": "api_cancelled"})
                return result
            if max_files and downloaded >= max_files:
                break
            params = dict(SSE_INQUIRIES_PARAMS)
            params["jsonCallBack"] = "jsonpCallback"
            params["pageHelp.pageNo"] = page
            params["pageHelp.beginPage"] = page
            params["pageHelp.cacheSize"] = 1
            params["pageHelp.endPage"] = page
            # 前端时间范围 → 服务端自动检索（createTime/createTimeEnd）
            if date_start:
                params["createTime"] = f"{date_start} 00:00:00"
            if date_end:
                params["createTimeEnd"] = f"{date_end} 23:59:59"
            if requested_keywords and requested_keywords[0]:
                params["stockcode"] = keyword
            try:
                response = session.get(SSE_QUERY_URL, params=params, headers=headers, timeout=20)
                response.raise_for_status()
                match = re.match(r"^\s*jsonpCallback\((.*)\)\s*;?\s*$", response.text, re.S)
                if not match:
                    raise ValueError("unexpected SSE JSONP response")
                payload = json.loads(match.group(1))
            except Exception as exc:
                logger.warning("SSE API failed keyword=%s page=%s: %s", keyword, page, exc)
                first_request_failed = keyword_index == 0 and page == 1
                break

            rows = _flatten_rows(payload.get("result") or payload.get("pageHelp", {}).get("data"))
            if not rows:
                break
            for row in rows:
                if max_files and downloaded >= max_files:
                    break
                title = str(row.get("docTitle") or row.get("TITLE") or "").strip()
                # 标题可能自带 .pdf/.doc 后缀，统一去掉避免双扩展名
                title = re.sub(r"\.(pdf|doc|docx)$", "", title, flags=re.I).strip()
                # 附件优先 PDF（extuploadPDFUrl），其次 docURL（.doc 文件，可能无协议前缀）
                doc_path = str(row.get("extuploadPDFUrl") or row.get("docURL") or "").strip()
                document_date = _normalize_date_value(row.get("createTime") or row.get("SSEDATE") or "")
                if not title or not doc_path or doc_path in seen_urls:
                    continue
                if not _date_in_range(document_date, date_start, date_end) or not _is_risk_row(row):
                    continue
                seen_urls.add(doc_path)
                matched += 1
                if doc_path.startswith("//"):
                    doc_url = "https:" + doc_path
                elif doc_path.startswith(("http://", "https://")):
                    doc_url = doc_path
                else:
                    doc_url = "https://" + doc_path
                matched_urls.append({"url": doc_url, "title": title})
                # .doc 附件以原扩展名保存；仅校验 PDF 时用 is_valid_pdf
                ext = ".pdf" if doc_url.lower().endswith(".pdf") else (".doc" if doc_url.lower().endswith(".doc") else "")
                target = os.path.join(save_dir, safe_pdf_name(title) + ext)
                if os.path.exists(target) and os.path.getsize(target) > 0:
                    existing += 1
                    continue
                if doc_url.lower().endswith(".pdf"):
                    ok = download_pdf(doc_url, target, headers=headers, referer="https://www.sse.com.cn/")
                else:
                    ok = _download_doc(doc_url, target, headers)
                if ok:
                    downloaded += 1
                    _report_progress(progress_cb, downloaded, max_files, save_dir, os.path.basename(target))
                elif downloaded == 0:
                    # CDN blocks direct requests — collect the URL for browser retry.
                    # Stop API download attempt after 3 consecutive non-existing failures
                    # to avoid wasting time on 100+ URLs that will all fail.
                    failed_attempts = len(matched_urls) - existing
                    if failed_attempts >= 3:
                        logger.warning("[SSE:API] CDN blocked %d downloads, aborting API — switching to browser",
                                       failed_attempts)
                        result = _result("sse", save_dir, 0)
                        result.update({"matched_files": matched, "existing_files_skipped": existing,
                                       "mode": "api_blocked", "matched_urls": matched_urls})
                        return result
            if len(rows) < int(SSE_INQUIRIES_PARAMS["pageHelp.pageSize"]):
                break
            time.sleep(0.2)
        if max_files and downloaded >= max_files:
            break

    if first_request_failed and downloaded == 0:
        return None
    result = _result("sse", save_dir, downloaded)
    result.update({"matched_files": matched, "existing_files_skipped": existing, "mode": "api"})
    return result


def _listing_page_url(base_url: str, page: int) -> str:
    return base_url if page <= 1 else urljoin(base_url, f"s_list_{page}.shtml")


def _scrape_official_listings(config: dict, save_dir: str) -> dict | None:
    """Scrape SSE's server-rendered regulatory-measure and discipline lists."""
    max_pages = min(max(int(config.get("max_pages", 5) or 1), 1), 50)
    max_files = max(int(config.get("max_files", 0) or 0), 0)
    date_start = config.get("date_start") or ""
    date_end = config.get("date_end") or ""
    progress_cb = config.get("progress_callback")
    headers = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.sse.com.cn/"}
    downloaded = matched = existing = 0
    seen_urls: set[str] = set()
    request_succeeded = False

    for base_url in SSE_RISK_LISTINGS:
        for page in range(1, max_pages + 1):
            if max_files and downloaded >= max_files:
                break
            page_url = _listing_page_url(base_url, page)
            try:
                response = requests.get(page_url, headers=headers, timeout=20)
                response.raise_for_status()
                response.encoding = "utf-8"
                request_succeeded = True
            except Exception as exc:
                logger.warning("SSE listing failed url=%s: %s", page_url, exc)
                break
            soup = BeautifulSoup(response.text, "html.parser")
            entries = soup.select("dd")
            if not entries:
                break
            page_had_pdf = False
            page_dates: list[str] = []
            for entry in entries:
                link = entry.select_one("a[href*='.pdf'], a[href*='.PDF']")
                if link is None:
                    continue
                page_had_pdf = True
                date_node = entry.find("span")
                document_date = (date_node.get_text(strip=True) if date_node else "")
                page_dates.append(document_date)
                if not _date_in_range(document_date, date_start, date_end):
                    continue
                title = str(link.get("title") or link.get_text(" ", strip=True)).strip()
                pdf_url = urljoin(base_url, str(link.get("href") or ""))
                if not title or not pdf_url or pdf_url in seen_urls:
                    continue
                seen_urls.add(pdf_url)
                matched += 1
                target = os.path.join(save_dir, safe_pdf_name(title))
                if is_valid_pdf(target):
                    existing += 1
                    continue
                if download_pdf(pdf_url, target, headers=headers, referer=base_url):
                    downloaded += 1
                    _report_progress(progress_cb, downloaded, max_files, save_dir, os.path.basename(target))
                if max_files and downloaded >= max_files:
                    break
            if not page_had_pdf:
                break
            # Lists are newest-first. Once a whole page is older than the
            # requested start date, later pages cannot contain a match.
            normalized_dates = [_normalize_date_value(value) for value in page_dates]
            if date_start and normalized_dates and all(value and value < date_start for value in normalized_dates):
                break
        if max_files and downloaded >= max_files:
            break

    if not request_succeeded:
        return None
    result = _result("sse", save_dir, downloaded)
    result.update({"matched_files": matched, "existing_files_skipped": existing, "mode": "official_listings"})
    if max_files and downloaded < max_files:
        result["limit_note"] = f"requested up to {max_files}; only {matched} unique announcements matched the filters"
    return result


def _scrape_browser(config: dict, save_dir: str) -> dict:
    logger.warning("[SSE:Browser] Starting browser scrape...")
    max_pages = min(max(int(config.get("max_pages", 5) or 1), 1), 50)
    max_files = max(int(config.get("max_files", 0) or 0), 0)
    # Safety cap on total scan attempts — max_files only limits NEW downloads.
    # Existing files are skipped freely and do NOT count toward the limit.
    # SSE loads ~1100 PDFs on the first page; use a high cap to cover them.
    max_attempts = 2000  # Cover all PDFs on the SSE first page
    progress_cb = config.get("progress_callback")
    downloaded = matched = existing = attempt = 0
    url = "https://www.sse.com.cn/disclosure/listedinfo/announcement/"
    driver = create_driver(download_dir=save_dir, headless=bool(config.get("headless", True)))
    logger.warning("[SSE:Browser] Driver created, navigating to page...")
    try:
        if not navigate_with_retry(driver, url):
            return _result("sse", save_dir, 0)

        # SSE page loads announcement list dynamically via AJAX.
        # Wait for the table/list to appear before scanning for PDF links.
        logger.warning("[SSE:Browser] Waiting for dynamic content to load...")
        try:
            from selenium.webdriver.support.ui import WebDriverWait
            from selenium.webdriver.support import expected_conditions as EC
            from selenium.webdriver.common.by import By
            WebDriverWait(driver, 15).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, "table, ul.list, .result-list, .data-list"))
            )
            logger.warning("[SSE:Browser] Dynamic content detected")
        except Exception:
            logger.warning("[SSE:Browser] No table/list found after 15s — page may be empty or structure changed")
            # Dump all link hrefs for debugging
            all_links = driver.execute_script("""
                var hrefs = [];
                var links = document.querySelectorAll('a');
                for (var i = 0; i < Math.min(links.length, 30); i++) {
                    hrefs.push(links[i].href);
                }
                return hrefs;
            """)
            logger.warning("[SSE:Browser] First 30 links on page: %s", all_links)
        time.sleep(3)  # extra buffer for JS rendering

        for page_num in range(1, max_pages + 1):
            # Use JavaScript to find all PDF links — no fragile XPath
            pdf_items = driver.execute_script("""
                var results = [];
                var seen = {};
                var links = document.querySelectorAll('a');
                for (var i = 0; i < links.length; i++) {
                    var href = (links[i].getAttribute('href') || '').toLowerCase();
                    if (href.indexOf('.pdf') < 0) continue;
                    var linkText = (links[i].textContent || '').trim();
                    // Skip generic "click to download" text
                    if (linkText === '点击下载公告文件' || linkText === '点击下载' || linkText === '下载') {
                        linkText = '';
                    }
                    // Try to get real title from parent row
                    var row = links[i].closest('tr');
                    var title = linkText;
                    var dateText = '';
                    if (row) {
                        var cells = row.querySelectorAll('td');
                        // Collect all td texts
                        var cellTexts = [];
                        for (var c = 0; c < cells.length; c++) {
                            var t = (cells[c].textContent || '').trim();
                            cellTexts.push(t);
                            // Extract date from cells with date pattern
                            var dm = t.match(/\\d{4}[-/]\\d{1,2}[-/]\\d{1,2}/);
                            if (dm && !dateText) dateText = dm[0];
                        }
                        if (!dateText) dateText = row.textContent || '';
                        // Find best title: prefer longest non-generic, non-date text
                        if (!title || title.length < 5) {
                            for (var c = 0; c < cellTexts.length; c++) {
                                var ct = cellTexts[c];
                                if (ct.length > 10 && !/^\\d{4}[-/]\\d{1,2}[-/]\\d{1,2}/.test(ct)
                                    && ct !== '点击下载公告文件' && ct !== '点击下载') {
                                    title = ct;
                                    break;
                                }
                            }
                        }
                        if (!title) title = linkText || (cellTexts.length > 1 ? cellTexts[1] : cellTexts[0]) || '';
                    }
                    if (!title || title.length < 2) continue;
                    var key = links[i].href;
                    if (seen[key]) continue;
                    seen[key] = true;
                    results.push({
                        url: links[i].href,
                        title: title.replace(/\\s+/g, ' ').substring(0, 200),
                        rowText: dateText || title
                    });
                }
                return results;
            """)
            logger.warning("[SSE:Browser] Page %d: found %d PDF links via JS", page_num, len(pdf_items) if pdf_items else 0)

            seen_urls: set[str] = set()
            for item in (pdf_items or []):
                if _is_cancelled(config):
                    logger.warning("[SSE:Browser] Cancelled during browser scrape")
                    result = _result("sse", save_dir, downloaded)
                    result.update({"matched_files": matched, "existing_files_skipped": existing, "mode": "browser_cancelled"})
                    return result
                if max_files and downloaded >= max_files:
                    break
                if attempt >= max_attempts:
                    logger.warning("[SSE:Browser] Reached max attempts (%d), stopping", max_attempts)
                    break
                pdf_url = item.get("url", "")
                title = item.get("title", "")
                row_text = item.get("rowText", "")
                if not pdf_url or not title or pdf_url in seen_urls:
                    continue
                seen_urls.add(pdf_url)

                date_text = row_text or title
                date_start = config.get("date_start", "")
                date_end = config.get("date_end", "")
                # Skip date filter if no range configured
                if date_start or date_end:
                    if not _date_in_range(date_text, date_start, date_end):
                        continue
                matched += 1
                attempt += 1
                target = os.path.join(save_dir, safe_pdf_name(title))
                if is_valid_pdf(target):
                    existing += 1
                    continue
                if _download_pdf_with_browser_session(driver, pdf_url, save_dir, title, url):
                    downloaded += 1
                    _report_progress(progress_cb, downloaded, max_files, save_dir, os.path.basename(target))
                    logger.warning("[SSE:Browser] Downloaded: %s", os.path.basename(target))

            if max_files and downloaded >= max_files:
                break

            # Try multiple ways to find "next page" button
            if page_num >= max_pages:
                break
            clicked = driver.execute_script("""
                // SSE pagination: search all clickable elements for "next page" text or arrows
                var all = document.querySelectorAll('a, button, li, span[onclick]');
                for (var i = 0; i < all.length; i++) {
                    var el = all[i];
                    var text = (el.textContent || '').trim();
                    var cls = (el.className || '').toLowerCase();
                    // Match by text
                    if (text === '下一页' || text === '下页' || text === '>' || text === '›' ||
                        text === '»' || text.includes('下一页') || text.includes('下页')) {
                        if (el.offsetParent !== null) { el.click(); return true; }
                    }
                    // Match by class name
                    if ((cls.includes('next') && !cls.includes('disabled')) ||
                        cls.includes('ant-pagination-next')) {
                        var a = el.querySelector('a') || el;
                        if (a.offsetParent !== null) { a.click(); return true; }
                    }
                }
                // Last resort: try common pagination container selectors
                var containers = document.querySelectorAll('.pagination, .ant-pagination, .page-bar, .pager, #pageDiv');
                for (var c = 0; c < containers.length; c++) {
                    var nextBtn = containers[c].querySelector('.next:not(.disabled) a, li.next a, a[rel=next]');
                    if (nextBtn && nextBtn.offsetParent !== null) { nextBtn.click(); return true; }
                }
                return false;
            """)
            if not clicked:
                logger.warning("[SSE:Browser] No next-page button found on page %d; stopping", page_num)
                break
            time.sleep(3)

    finally:
        driver.quit()
    result = _result("sse", save_dir, downloaded)
    result.update({"matched_files": matched, "existing_files_skipped": existing, "mode": "browser"})
    logger.warning("[SSE:Browser] Done: downloaded=%d matched=%d existing=%d", downloaded, matched, existing)
    return result


def _scrape_measures(config: dict, save_dir: str) -> dict | None:
    """爬取上交所监管措施页的四类纪律处分文件（公开谴责/公开认定/监管警示/通报批评）。

    页面提供原生“监管类型”下拉筛选；选择类型后表格 JS 刷新（不跳转 URL），
    每行纪律处分在处理事由列带 PDF 附件链接（监管工作函等其他类型无附件，不收集）。
    """
    logger.warning("[SSE:Measures] Starting discipline scrape (%s)...", "/".join(DISCIPLINE_TYPES))
    max_pages = min(max(int(config.get("max_pages", 5) or 1), 1), 50)
    max_files = max(int(config.get("max_files", 0) or 0), 0)
    date_start = _normalize_date_value(config.get("date_start", ""))
    date_end = _normalize_date_value(config.get("date_end", ""))
    progress_cb = config.get("progress_callback")

    downloaded = matched = existing = 0
    pages_exhausted = False
    seen_urls: set[str] = set()
    driver = create_driver(download_dir=save_dir, headless=bool(config.get("headless", True)))
    page_opened = False
    try:
        if not navigate_with_retry(driver, SSE_MEASURES_URL):
            logger.warning("[SSE:Measures] Failed to open measures page")
            result = _result("sse", save_dir, 0)
            result.update({"matched_files": 0, "existing_files_skipped": 0, "mode": "measures_open_failed"})
            return result
        page_opened = True
        try:
            from selenium.webdriver.support.ui import WebDriverWait
            from selenium.webdriver.support import expected_conditions as EC
            from selenium.webdriver.common.by import By
            WebDriverWait(driver, 15).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, "table tbody tr"))
            )
        except Exception:
            logger.warning("[SSE:Measures] Table did not appear within 15s")
        time.sleep(2)

        for type_name in DISCIPLINE_TYPES:
            if _is_cancelled(config):
                break
            if max_files and downloaded >= max_files:
                break
            # 在“监管类型”下拉里选择当前类型（页面 JS 刷新表格）
            applied = driver.execute_script(_SELECT_TYPE_JS, type_name)
            if not applied:
                logger.warning("[SSE:Measures] Could not locate type select for %s", type_name)
                continue
            # 等待筛选生效：表格第一行的监管类型变为目标类型（最多 15s）
            effective = False
            for _wait in range(15):
                first_type = str(driver.execute_script(_FIRST_ROW_TYPE_JS) or "")
                if first_type.startswith(type_name):
                    effective = True
                    break
                time.sleep(1)
            if not effective:
                logger.warning("[SSE:Measures] Filter %s did not take effect (first row=%s)", type_name, first_type)
            else:
                logger.warning("[SSE:Measures] Type filter applied: %s (%s)", type_name, applied)

            prev_first_key = ""
            for page in range(1, max_pages + 1):
                if _is_cancelled(config):
                    break
                if max_files and downloaded >= max_files:
                    break
                rows = driver.execute_script(_EXTRACT_ROWS_JS) or []
                if not rows:
                    logger.warning("[SSE:Measures] %s page %d: no rows", type_name, page)
                    break
                page_had_match = False
                all_older = True
                for row in rows:
                    if max_files and downloaded >= max_files:
                        break
                    row_type = str(row.get("type") or "")
                    title = str(row.get("title") or "").strip()
                    pdf_url = str(row.get("url") or "").strip()
                    row_date = _normalize_date_value(row.get("date") or "")
                    # 只收纪律处分四类；其他类型（监管工作函等）直接跳过
                    if row_type not in DISCIPLINE_TYPES and not any(row_type.startswith(t) for t in DISCIPLINE_TYPES):
                        continue
                    page_had_match = True
                    if row_date and date_start and row_date >= date_start:
                        all_older = False
                    if not pdf_url or pdf_url in seen_urls:
                        continue
                    if not _date_in_range(row_date, date_start, date_end):
                        continue
                    seen_urls.add(pdf_url)
                    matched += 1
                    # 文件名不带类型前缀；本地/上传目录已有同名文件则跳过，不重复命名
                    saved_name = safe_pdf_name(title)
                    if _already_saved(save_dir, saved_name):
                        existing += 1
                        continue
                    if _download_pdf_with_browser_session(driver, pdf_url, save_dir, saved_name, SSE_MEASURES_URL):
                        downloaded += 1
                        _report_progress(progress_cb, downloaded, max_files, save_dir, saved_name)
                        logger.warning("[SSE:Measures] Downloaded (%d): %s", downloaded, saved_name[:60])
                if _is_cancelled(config):
                    break
                if max_files and downloaded >= max_files:
                    break
                # 整页日期都早于 date_start（倒序列表）→ 停止该类型翻页
                if date_start and rows and all_older:
                    logger.warning("[SSE:Measures] %s page %d all older than %s; moving on", type_name, page, date_start)
                    break
                # 翻页：点击“下一页”，等待表格刷新
                if page >= max_pages:
                    # 达到页数上限；若仍有下一页则说明数据未爬完
                    has_next = bool(driver.execute_script("return !!document.querySelector('li.next a')"))
                    if has_next:
                        pages_exhausted = True
                    break
                clicked = driver.execute_script(_CLICK_NEXT_JS)
                if not clicked:
                    logger.warning("[SSE:Measures] %s: no next page", type_name)
                    break
                # 等待表格刷新（第一行处理日期变化）
                try:
                    from selenium.webdriver.support.ui import WebDriverWait as WD
                    from selenium.webdriver.common.by import By as BB
                    WD(driver, 12).until(lambda d: (d.execute_script(_EXTRACT_ROWS_JS) or [{}])[0].get("date") != (prev_first_key if prev_first_key else None))
                except Exception:
                    logger.warning("[SSE:Measures] %s page %d refresh wait failed", type_name, page)
                time.sleep(1.5)
                first_row = (driver.execute_script(_EXTRACT_ROWS_JS) or [{}])[0]
                prev_first_key = first_row.get("date") or ""
    finally:
        driver.quit()

    result = _result("sse", save_dir, downloaded)
    result.update({
        "matched_files": matched,
        "existing_files_skipped": existing,
        "mode": "measures",
        "page_opened": page_opened,
        "pages_exhausted": pages_exhausted,
    })
    logger.warning("[SSE:Measures] Done: downloaded=%d matched=%d existing=%d", downloaded, matched, existing)
    return result


def run(config: dict) -> dict:
    save_dir = os.path.join(DATA_DIR, "risk_events", "sse")
    os.makedirs(save_dir, exist_ok=True)

    # 只爬纪律处分四类（公开谴责/公开认定/监管警示/通报批评）
    return _scrape_measures(config, save_dir)
