"""Independent Shenzhen Stock Exchange risk-event scraper.

Uses a CDP-launched real Chrome browser to bypass SZSE's JA3/JA4 TLS
fingerprinting, which blocks standard WebDriver and requests-based
connections with ``net::ERR_CONNECTION_CLOSED``.

No CDN fallback — every download flows through the live browser session.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
import urllib.parse
from urllib.parse import urljoin

from .risk_event_scraper import DATA_DIR, _date_in_range, _download_pdf_with_browser_session, _is_cancelled, _report_progress, _result
from .utils import (
    create_cdp_driver,
    download_pdf,
    find_with_fallback,
    is_valid_pdf,
    navigate_with_retry,
    quit_cdp_driver,
    safe_pdf_name,
)

logger = logging.getLogger(__name__)

# SZSE 自律监管措施 / 纪律处分 公告列表页
SZSE_URL = "https://www.szse.cn/disclosure/supervision/measure/index.html"

# 纪律处分查询页 + 官方 JSON 查询接口（抓包确认）
# GET https://www.szse.cn/api/report/ShowReport/data?SHOWTYPE=JSON&CATALOGID=1800_jgxxgk_cf
#   &TABKEY=tab2&selectGsbk=0&txtStartDate=YYYY-MM-DD&txtEndDate=YYYY-MM-DD&PAGENO=1
# 响应: [{"metadata": {pagesize, pageno, pagecount, recordcount}, "data": [...]}]
# data 行: xx_gsdm 代码 / jc_gsjc 简称 / xx_fwrq 日期 / xx_cflb 处分类别 / xx_bt 标题 / ck 附件(encode-open PDF 路径)
SZSE_PUNISH_URL = "https://www.szse.cn/disclosure/supervision/measure/pushish/index.html"
SZSE_API_URL = "https://www.szse.cn/api/report/ShowReport/data"
SZSE_PUNISH_CATALOGID = "1800_jgxxgk_cf"
# 附件真实域名（抓包确认）：encode-open 的 /UpFiles/... 路径挂在 reportdocs.static.szse.cn
SZSE_ATTACHMENT_BASE = "https://reportdocs.static.szse.cn"

# 页面上下文同源 fetch（由真实 Chrome 发起，绕开深交所 JA3/JA4 指纹拦截）
_FETCH_JSON_JS = """
const url = arguments[0];
const callback = arguments[arguments.length - 1];
fetch(url, { credentials: 'include', headers: { 'Accept': 'application/json, text/plain, */*' } })
  .then((r) => r.text())
  .then((t) => callback({ ok: true, text: t }))
  .catch((e) => callback({ ok: false, error: String(e) }));
"""


def _fetch_api_json(driver, url: str) -> str | None:
    """在已打开的深交所页面上下文里同源 fetch 接口，返回 JSON 文本。"""
    try:
        driver.set_script_timeout(40)
        result = driver.execute_async_script(_FETCH_JSON_JS, url)
        if not result or not result.get("ok"):
            logger.warning("[SZSE:API] fetch failed: %s", (result or {}).get("error"))
            return None
        return result.get("text") or ""
    except Exception as exc:
        logger.warning("[SZSE:API] execute_async_script failed: %s", exc)
        return None


def _parse_pdf_path(ck_html: str) -> str:
    """从 data.ck 的 HTML 片段里解析真实 PDF 路径（encode-open 优先）。"""
    if not ck_html:
        return ""
    match = re.search(r"encode-open=['\"]([^'\"]+)['\"]", ck_html)
    if match:
        return match.group(1).strip()
    match = re.search(r"href=['\"]([^'\"]+\.pdf)['\"]", ck_html, re.I)
    return match.group(1).strip() if match else ""


def _scrape_szse_api(driver, config: dict, save_dir: str) -> dict | None:
    """通过深交所官方 JSON 查询接口抓取纪律处分公告。

    前端设置的时间范围直接作为 txtStartDate / txtEndDate 传入接口，
    由服务端按时间自动检索；PAGENO 翻页受 max_pages 限制。
    返回 None 表示接口不可用（由上层回退到列表页抓取）。
    """
    logger.warning("[SZSE:API] Starting official query-API scrape...")
    max_pages = min(max(int(config.get("max_pages", 5) or 1), 1), 50)
    max_files = max(int(config.get("max_files", 0) or 0), 0)
    date_start = (config.get("date_start") or "").strip()
    date_end = (config.get("date_end") or "").strip()
    progress_cb = config.get("progress_callback")
    downloaded = matched = existing = 0
    pagecount = 0
    api_reachable = False
    pages_exhausted = False

    for page in range(1, max_pages + 1):
        if _is_cancelled(config):
            logger.warning("[SZSE:API] Cancelled during API scrape")
            result = _result("szse", save_dir, downloaded)
            result.update({"matched_files": matched, "existing_files_skipped": existing, "mode": "api_cancelled"})
            return result
        if max_files and downloaded >= max_files:
            break

        query = (
            f"{SZSE_API_URL}?SHOWTYPE=JSON&CATALOGID={SZSE_PUNISH_CATALOGID}&TABKEY=tab2"
            f"&selectGsbk=0"
            f"&txtStartDate={urllib.parse.quote(date_start)}"
            f"&txtEndDate={urllib.parse.quote(date_end)}"
            f"&PAGENO={page}&random={time.time()}"
        )
        payload_text = _fetch_api_json(driver, query)
        if payload_text is None:
            if page == 1:
                return None
            break
        api_reachable = True
        try:
            payload = json.loads(payload_text)
            meta = (payload[0] or {}).get("metadata", {}) if payload else {}
            rows = (payload[0] or {}).get("data") or []
            pagecount = int(meta.get("pagecount") or 0)
        except Exception as exc:
            logger.warning("[SZSE:API] parse payload failed page=%d: %s", page, exc)
            break
        if not rows:
            break
        for row in rows:
            if max_files and downloaded >= max_files:
                break
            raw_title = str(row.get("xx_bt") or "").strip()
            gsjc = str(row.get("jc_gsjc") or "").strip()
            raw_path = _parse_pdf_path(str(row.get("ck") or ""))
            if not raw_title or not raw_path:
                continue
            title = f"{gsjc} {raw_title}".strip() if gsjc else raw_title
            pdf_url = urljoin(SZSE_ATTACHMENT_BASE + "/", raw_path.lstrip("/"))
            matched += 1
            target = os.path.join(save_dir, safe_pdf_name(title))
            if is_valid_pdf(target):
                existing += 1
                continue
            if _download_pdf_with_browser_session(driver, pdf_url, save_dir, title, SZSE_PUNISH_URL):
                downloaded += 1
                _report_progress(progress_cb, downloaded, max_files, save_dir, os.path.basename(target))
        if pagecount and page >= pagecount:
            break
        time.sleep(0.4)

    if not api_reachable and downloaded == 0 and matched == 0:
        return None
    # 爬满允许页数但总页数更多 → 提示扩大页数
    pages_exhausted = bool(pagecount and page >= max_pages and page < pagecount)
    result = _result("szse", save_dir, downloaded)
    result.update({"matched_files": matched, "existing_files_skipped": existing, "mode": "official_api",
                   "pages_exhausted": pages_exhausted})
    if max_files and downloaded < max_files and matched:
        result["limit_note"] = f"requested up to {max_files}; matched {matched} announcements in range"
    logger.warning("[SZSE:API] done: downloaded=%d matched=%d existing=%d", downloaded, matched, existing)
    return result

# SZSE sometimes hides real PDF URLs behind the ``encode-open`` attribute
# (an encrypted/encoded URL that the browser JS decodes on click).  We try
# both the ``href`` and the ``encode-open`` attribute.
PDF_LINK_XPATH = "//a[contains(translate(@href,'PDF','pdf'),'.pdf') or @encode-open]"


def _extract_pdf_url(link) -> str:
    """Return the real PDF URL from a link element.

    Prefers ``encode-open`` (the decoded URL) over plain ``href`` because
    SZSE encodes many PDF links.  /UpFiles/... 路径挂在附件 CDN
    reportdocs.static.szse.cn 上（www.szse.cn/UpFiles 返回 404）。
    """
    raw = link.get_attribute("encode-open") or link.get_attribute("href") or ""
    raw = raw.strip()
    if raw.startswith("/UpFiles/") or raw.startswith("/upfiles/"):
        return SZSE_ATTACHMENT_BASE + raw
    return urljoin(SZSE_URL, raw)


def _extract_title(link, container_text: str) -> str:
    """Extract a human-readable title from the link element."""
    title = (
        link.get_attribute("title")
        or link.text
        or container_text.split("\n")[0]
    )
    return (title or "").strip().replace("\n", "")


def run(config: dict) -> dict:
    """Scrape SZSE disciplinary-measure announcements via CDP-launched Chrome.

    The browser is launched as a normal process (NOT through WebDriver) so
    that the TLS ClientHello is indistinguishable from a user's browser.
    Selenium attaches afterwards via ``debuggerAddress``.
    """
    save_dir = os.path.join(DATA_DIR, "risk_events", "szse")
    os.makedirs(save_dir, exist_ok=True)

    max_pages = min(max(int(config.get("max_pages", 5) or 1), 1), 50)
    max_files = max(int(config.get("max_files", 0) or 0), 0)
    date_start = config.get("date_start") or ""
    date_end = config.get("date_end") or ""
    progress_cb = config.get("progress_callback")
    headless = bool(config.get("headless", True))

    downloaded = 0
    matched = 0
    existing = 0
    seen_urls: set[str] = set()
    error_msg = ""

    driver = None
    try:
        # ── Launch real Chrome via CDP ──────────────────────────────
        cdp_failed = False
        try:
            driver = create_cdp_driver(
                download_dir=save_dir,
                headless=headless,
                page_load_timeout=90,
            )
        except RuntimeError as exc:
            # CDP launch failed — fall back to regular WebDriver
            logger.warning("CDP driver launch failed: %s. Falling back to Edge WebDriver.", exc)
            cdp_failed = True
            from .utils import create_driver
            driver = create_driver(download_dir=save_dir, headless=headless, page_load_timeout=90)

        # ── Step 1: 官方查询接口（时间范围服务端自动检索 + PAGENO 分页）──
        if navigate_with_retry(driver, SZSE_PUNISH_URL, max_attempts=3, base_delay=5.0, page_load_timeout=90):
            time.sleep(2)
            api_result = _scrape_szse_api(driver, config, save_dir)
            if api_result is not None:
                return api_result
        else:
            logger.warning("[SZSE] punish page could not be loaded; falling back to listing scrape")

        # ── Step 2: 回退浏览器列表页抓取 ──────────────────────────
        if not navigate_with_retry(driver, SZSE_URL, max_attempts=3, base_delay=5.0, page_load_timeout=90):
            error_msg = "SZSE page could not be loaded after 3 attempts"
            logger.error(error_msg)
            result = _result("szse", save_dir, 0)
            result["error"] = error_msg
            return result

        # Let the SZSE JS decode ``encode-open`` attributes.
        time.sleep(3)

        # ── Paginate through the listing ───────────────────────────
        for page in range(1, max_pages + 1):
            if _is_cancelled(config):
                logger.warning("[SZSE] Cancelled during scrape")
                break
            if max_files and downloaded >= max_files:
                break

            links = driver.find_elements("xpath", PDF_LINK_XPATH)
            page_had_match = False

            for link in links:
                if max_files and downloaded >= max_files:
                    break

                # Get the container text for date filtering
                try:
                    container = link.find_element(
                        "xpath", "./ancestor::*[self::tr or self::li or self::div][1]"
                    ).text
                except Exception:
                    container = link.text or ""

                if not _date_in_range(container, date_start, date_end):
                    continue

                title = _extract_title(link, container)
                pdf_url = _extract_pdf_url(link)

                if not title or not pdf_url or pdf_url in seen_urls:
                    continue

                seen_urls.add(pdf_url)
                page_had_match = True
                matched += 1

                target = os.path.join(save_dir, safe_pdf_name(title))
                if is_valid_pdf(target):
                    existing += 1
                    continue

                if _download_pdf_with_browser_session(driver, pdf_url, save_dir, title, SZSE_URL):
                    downloaded += 1
                    _report_progress(progress_cb, downloaded, max_files, save_dir, os.path.basename(target))

            # ── Next page ──────────────────────────────────────────
            if max_files and downloaded >= max_files:
                break

            if page == max_pages:
                break

            # If no PDF links matched on this page, later pages are
            # unlikely to yield results (SZSE lists newest-first).
            if not page_had_match:
                logger.info("No matching PDFs on page %d; stopping pagination.", page)
                break

            next_button, _, _ = find_with_fallback(
                driver,
                [
                    ("next", "//li[contains(@class,'next') and not(contains(@class,'disabled'))]//a"),
                    ("next text", "//a[contains(.,'下一页') or contains(.,'下页')]"),
                ],
                timeout=3,
            )
            if next_button is None:
                logger.info("No 'next page' button found; stopping pagination.")
                break

            driver.execute_script("arguments[0].click();", next_button)
            time.sleep(3)  # Let the SZSE JS render the next page

    finally:
        if driver is not None:
            try:
                quit_cdp_driver(driver)
            except Exception as exc:
                logger.warning("Failed to quit CDP driver: %s", exc)

    # ── Build result ───────────────────────────────────────────────
    result = _result("szse", save_dir, downloaded)
    result.update({
        "matched_files": matched,
        "existing_files_skipped": existing,
        "mode": "cdp_browser",
    })
    if error_msg:
        result["error"] = error_msg
    if max_files and downloaded < max_files:
        result["limit_note"] = (
            f"requested up to {max_files}; "
            f"only {matched} unique announcements matched the filters"
        )

    logger.info(
        "SZSE scrape complete: downloaded=%d matched=%d existing=%d",
        downloaded, matched, existing,
    )
    return result
