"""Independent Beijing Stock Exchange disciplinary-action scraper."""

from __future__ import annotations

import logging
import os
import re
import time

from .risk_event_scraper import DATA_DIR, _date_in_range, _download_pdf_with_browser_session, _is_cancelled, _report_progress, _result
from .utils import create_driver, find_with_fallback, is_valid_pdf, navigate_with_retry, safe_pdf_name

logger = logging.getLogger(__name__)
BSE_URL = "https://www.bse.cn/disclosure/disciplinary_aciton.html"


def _row_pdf(row, date_start: str, date_end: str):
    """Extract PDF link and title from a table row or list item.
    
    BSE page structure varies — tries <td> cells first (old table layout),
    then falls back to scanning all child elements.
    """
    cells = row.find_elements("xpath", "./td")
    if not cells:
        # Not a table row — try all child elements
        cells = row.find_elements("xpath", "./*")
    if len(cells) < 3:
        return None
    # Try to find the PDF link in any cell/child
    pdf_link = None
    title = ""
    date_text = ""
    for cell in cells:
        cell_text = (cell.text or "").strip()
        # Detect date pattern
        if not date_text and re.search(r'\d{4}[-/年]\d{1,2}[-/月]\d{1,2}', cell_text):
            date_text = cell_text
        try:
            link = cell.find_element("xpath", ".//a[contains(translate(@href,'PDF','pdf'),'.pdf')]")
            pdf_link = link
            title = (link.get_attribute("title") or link.text or cell_text).strip().replace("\n", " ")
            break
        except Exception:
            continue
    if pdf_link is None or not title:
        return None
    if date_start or date_end:
        if not date_text:
            # Try row-level text for date
            date_text = (row.text or "").strip()
        if not _date_in_range(date_text, date_start, date_end):
            return None
    url = pdf_link.get_attribute("href") or ""
    return (title, url) if title and url else None


def run(config: dict) -> dict:
    save_dir = os.path.join(DATA_DIR, "risk_events", "bse")
    os.makedirs(save_dir, exist_ok=True)
    max_pages = min(max(int(config.get("max_pages", 5) or 1), 1), 50)
    max_files = max(int(config.get("max_files", 0) or 0), 0)
    date_start = config.get("date_start") or ""
    date_end = config.get("date_end") or ""
    progress_cb = config.get("progress_callback")
    downloaded = matched = existing = 0
    pages_exhausted = False
    seen_urls: set[str] = set()
    driver = create_driver(download_dir=save_dir, headless=bool(config.get("headless", True)))
    try:
        if not navigate_with_retry(driver, BSE_URL):
            result = _result("bse", save_dir, 0)
            result["error"] = "BSE page could not be loaded"
            return result
        time.sleep(3)
        # BSE page has iframes for header/nav — ensure we stay on the main
        # page where the disciplinary action table is rendered.  Do NOT
        # switch into an iframe; the table is in the top-level document.
        driver.switch_to.default_content()
        time.sleep(2)
        for page in range(1, max_pages + 1):
            if _is_cancelled(config):
                logger.warning("[BSE] Cancelled during scrape")
                break
            # Try multiple table/row selectors — BSE may use <table>, <ul>, or <div> layouts
            rows = driver.find_elements("xpath", "//table//tr")
            if not rows:
                rows = driver.find_elements("xpath", "//ul[contains(@class,'list')]//li")
            if not rows:
                rows = driver.find_elements("xpath", "//div[contains(@class,'list') or contains(@class,'table')]//div[contains(@class,'row') or contains(@class,'item')]")
            logger.info("BSE page %d: found %d candidate rows", page, len(rows))
            # Dump page text sample for debugging
            if not rows:
                body_text = driver.find_element("xpath", "//body").text[:500]
                logger.warning("BSE: no rows found on page %d. Body text[:500]: %s", page, body_text)
            for row in rows:
                if max_files and downloaded >= max_files:
                    break
                item = _row_pdf(row, date_start, date_end)
                if item is None:
                    continue
                title, pdf_url = item
                if pdf_url in seen_urls:
                    continue
                seen_urls.add(pdf_url)
                matched += 1
                target = os.path.join(save_dir, safe_pdf_name(title))
                if is_valid_pdf(target):
                    existing += 1
                    continue
                if _download_pdf_with_browser_session(driver, pdf_url, save_dir, title, BSE_URL):
                    downloaded += 1
                    _report_progress(progress_cb, downloaded, max_files, save_dir, os.path.basename(target))
            if max_files and downloaded >= max_files:
                break
            # Try multiple pagination selectors — BSE page structure changes
            # between site updates.
            next_button, _, _ = find_with_fallback(driver, [
                ("next li", "//li[contains(@class,'next') and not(contains(@class,'disabled'))]//a"),
                ("next text", "//a[contains(.,'下一页') or contains(.,'下页')]"),
                ("next btn", "//button[contains(.,'下一页') or contains(.,'下页') or contains(text(),'>')]"),
                ("next pagination a", "//div[contains(@class,'pagination')]//a[contains(.,'下一页') or contains(.,'下页')]"),
                ("next ant-pagination", "//li[contains(@class,'ant-pagination-next') and not(contains(@class,'disabled'))]//a"),
                ("next page-link", "//a[contains(@class,'next') or contains(@rel,'next')]"),
            ], timeout=2)
            if page == max_pages or next_button is None:
                if next_button is None:
                    logger.warning("BSE: no next-page button found, stopping at page %d", page)
                else:
                    pages_exhausted = True
                break
            driver.execute_script("arguments[0].click();", next_button)
            time.sleep(3)  # Wait for AJAX table reload
    finally:
        driver.quit()

    result = _result("bse", save_dir, downloaded)
    result.update({"matched_files": matched, "existing_files_skipped": existing, "mode": "browser_table",
                   "pages_exhausted": pages_exhausted})
    if downloaded < max_files and max_files:
        result["limit_note"] = f"requested up to {max_files}; only {matched} unique announcements matched the filters"
    return result
