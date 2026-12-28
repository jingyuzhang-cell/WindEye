"""Shared risk-event dispatch and result helpers.

Exchange-specific crawling code lives in sse_risk_event_scraper.py,
szse_risk_event_scraper.py, and bse_risk_event_scraper.py.
"""

from __future__ import annotations

import logging
import os
import re
import time
from datetime import date, datetime

from data_collection.scrapers.utils import (
    download_pdf,
    ensure_dir,
    is_valid_pdf,
    safe_pdf_name,
)

DATA_DIR = os.getenv("SCRAPER_DATA_DIR") or os.path.join(os.path.dirname(__file__), "data")
SOURCE_LABELS = {"sse": "上交所", "szse": "深交所", "bse": "北交所", "csrc": "证监会"}
logger = logging.getLogger(__name__)


def _is_cancelled(config: dict) -> bool:
    """Check whether the calling thread should abort early.

    Thread-safe: reads a threading.Event that the async service layer sets
    when the user requests cancellation.
    """
    cancel_event = config.get("_cancel_event")
    return cancel_event is not None and cancel_event.is_set()


def _normalize_date_value(value: str) -> str:
    if not value:
        return ""
    text = str(value).strip().replace("/", "-").replace(".", "-")
    match = re.search(r"(\d{4})[-年](\d{1,2})[-月](\d{1,2})", text)
    if not match:
        return ""
    year, month, day = match.groups()
    return f"{year}-{int(month):02d}-{int(day):02d}"


def _parse_date_value(value: str) -> date | None:
    normalized = _normalize_date_value(value)
    return datetime.strptime(normalized, "%Y-%m-%d").date() if normalized else None


def _extract_date_from_text(text: str) -> str:
    match = re.search(r"(\d{4}[./-]\d{1,2}[./-]\d{1,2}|\d{4}年\d{1,2}月\d{1,2}日)", text or "")
    return _normalize_date_value(match.group(1)) if match else ""


def _date_in_range(text: str, date_start: str, date_end: str) -> bool:
    if not date_start and not date_end:
        return True
    current = _parse_date_value(_extract_date_from_text(text))
    if current is None:
        return True
    start = _parse_date_value(date_start)
    end = _parse_date_value(date_end)
    return not ((start and current < start) or (end and current > end))


def _pdf_files(save_dir: str, source: str) -> list[dict]:
    files: list[dict] = []
    if not os.path.isdir(save_dir):
        return files
    for name in sorted(os.listdir(save_dir)):
        path = os.path.join(save_dir, name)
        if not is_valid_pdf(path):
            continue
        size = os.path.getsize(path)
        files.append({
            "source": source,
            "sourceLabel": SOURCE_LABELS.get(source, source.upper()),
            "fileName": name,
            "savedName": name,
            "filePath": os.path.abspath(path),
            "sizeBytes": size,
            "sizeDisplay": f"{size / 1024:.1f} KB",
            "collectedAt": datetime.fromtimestamp(os.path.getmtime(path)).isoformat(),
            "validPdf": True,
        })
    return files


def _result(source: str, save_dir: str, downloaded_count: int) -> dict:
    files = _pdf_files(save_dir, source)
    return {
        "source": source,
        "sourceLabel": SOURCE_LABELS.get(source, source.upper()),
        "files_downloaded": downloaded_count,
        "records": downloaded_count,
        "save_dir": save_dir,
        "files": files,
        "valid_pdf_count": len(files),
    }


def _report_progress(cb, downloaded: int, target: int, save_dir: str, filename: str) -> None:
    if cb is None:
        return
    try:
        path = os.path.join(save_dir, filename)
        cb({
            "downloaded_count": downloaded,
            "target_count": target or 0,
            "file": {
                "source": os.path.basename(os.path.normpath(save_dir)),
                "fileName": filename,
                "filePath": path,
                "sizeBytes": os.path.getsize(path) if os.path.isfile(path) else 0,
                "collectedAt": datetime.now().isoformat(),
            },
        })
    except Exception:
        logger.debug("Progress callback failed", exc_info=True)


def _download_pdf_with_browser_session(driver, pdf_url: str, save_dir: str, title: str, referer: str) -> bool:
    """Download with requests while reusing the browser session."""
    target = os.path.join(save_dir, safe_pdf_name(title or pdf_url.rsplit("/", 1)[-1]))
    if is_valid_pdf(target):
        return False
    cookies: dict[str, str] = {}
    headers: dict[str, str] = {}
    try:
        cookies = {item["name"]: item["value"] for item in driver.get_cookies()}
        user_agent = driver.execute_script("return navigator.userAgent")
        if user_agent:
            headers["User-Agent"] = user_agent
    except Exception:
        pass
    # Strategy 1: requests with browser cookies
    if download_pdf(pdf_url, target, cookies=cookies, headers=headers, referer=referer):
        return True
    # Strategy 2: browser fetch API
    if _download_pdf_via_browser_fetch(driver, pdf_url, target):
        return True
    # Strategy 3: navigate browser directly to the PDF URL (triggers auto-download)
    return _download_pdf_via_navigation(driver, pdf_url, target)


def _download_pdf_via_navigation(driver, pdf_url: str, target: str) -> bool:
    """Download PDF by navigating the browser directly to the URL.
    Relies on Selenium's auto-download preferences to save the file."""
    download_dir = os.path.dirname(target)
    os.makedirs(download_dir, exist_ok=True)
    # List files before download to detect new files
    before: set[str] = set()
    try:
        before = {os.path.join(download_dir, f) for f in os.listdir(download_dir)}
    except Exception:
        pass

    try:
        logger.info("browser_nav: navigating to %s", pdf_url[:100])
        current_handle = driver.current_window_handle
        # Set short timeout for PDF downloads (they don't render as pages)
        old_timeout = driver.timeouts.page_load if hasattr(driver, 'timeouts') else 30
        try:
            driver.set_page_load_timeout(10)
        except Exception:
            pass
        # Open PDF in new tab via window.open
        driver.execute_script("window.open(arguments[0], '_blank');", pdf_url)
        time.sleep(2)
        handles = driver.window_handles
        if len(handles) > 1:
            driver.switch_to.window(handles[-1])
            time.sleep(3)  # Wait for download
            try:
                driver.close()
            except Exception:
                pass
            driver.switch_to.window(current_handle)
        else:
            # Fallback: navigate in current window
            try:
                driver.get(pdf_url)
            except Exception:
                pass  # Timeout is expected for PDF
            time.sleep(3)
        # Restore timeout
        try:
            driver.set_page_load_timeout(old_timeout)
        except Exception:
            pass
        # Check for new files
        after: set[str] = set()
        try:
            after = {os.path.join(download_dir, f) for f in os.listdir(download_dir)}
        except Exception:
            pass
        new_files = after - before
        for fp in new_files:
            if fp.endswith('.pdf') and is_valid_pdf(fp, min_size=1024):
                if os.path.abspath(fp) != os.path.abspath(target):
                    try:
                        os.replace(fp, target)
                    except OSError:
                        pass
                logger.info("browser_nav: downloaded %s", os.path.basename(target))
                return True
        # Also check if target itself was created
        if os.path.isfile(target) and is_valid_pdf(target, min_size=1024):
            logger.info("browser_nav: downloaded %s", os.path.basename(target))
            return True
        logger.warning("browser_nav: no new PDF found after navigating to %s", pdf_url[:100])
        return False
    except Exception as exc:
        logger.warning("browser_nav failed for %s: %s", pdf_url, exc)
        return False


def _download_pdf_via_browser_fetch(driver, pdf_url: str, target: str) -> bool:
    """Download PDF using the browser's fetch API to bypass CDN protection."""
    try:
        result = driver.execute_script("""
            async function downloadPDF() {
                try {
                    const resp = await fetch(arguments[0], {method: 'GET', credentials: 'include'});
                    if (!resp.ok) return JSON.stringify({error: 'HTTP ' + resp.status, status: resp.status});
                    const ct = resp.headers.get('content-type') || '';
                    const buf = await resp.arrayBuffer();
                    if (buf.byteLength < 100) return JSON.stringify({error: 'Too small: ' + buf.byteLength + ' bytes', ct: ct});
                    const bytes = new Uint8Array(buf);
                    // Check PDF magic
                    if (bytes[0] !== 0x25 || bytes[1] !== 0x50) {
                        // Return first bytes as hex for debugging
                        let hex = '';
                        for (let i = 0; i < Math.min(20, bytes.length); i++) {
                            hex += bytes[i].toString(16).padStart(2, '0');
                        }
                        return JSON.stringify({error: 'Not PDF', ct: ct, firstBytes: hex});
                    }
                    let binary = '';
                    for (let i = 0; i < bytes.byteLength; i++) {
                        binary += String.fromCharCode(bytes[i]);
                    }
                    return btoa(binary);
                } catch(e) {
                    return JSON.stringify({error: e.message || String(e)});
                }
            }
            return downloadPDF();
        """, pdf_url)
        if not result or len(result) < 100:
            logger.warning("browser_fetch: short response for %s: %s", pdf_url, result[:200] if result else '(null)')
            return False
        if result.startswith("{"):
            logger.warning("browser_fetch: error for %s: %s", pdf_url, result[:300])
            return False
        import base64
        pdf_data = base64.b64decode(result)
        if pdf_data[:4] != b"%PDF":
            logger.warning("browser_fetch: not a PDF for %s (magic=%s)", pdf_url, pdf_data[:20].hex())
            return False
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "wb") as f:
            f.write(pdf_data)
        if is_valid_pdf(target, min_size=1024):
            return True
        try:
            os.remove(target)
        except OSError:
            pass
        return False
    except Exception as exc:
        logger.warning("browser_fetch failed for %s: %s", pdf_url, exc)
        return False


def run_risk_event_scraper(config: dict) -> dict:
    """Dispatch one source to its independent scraper module."""
    source = str(config.get("source") or "sse").lower()
    max_pages = int(config.get("max_pages", 5) or 0)
    if max_pages <= 0:
        save_dir = os.path.join(DATA_DIR, "risk_events", source)
        ensure_dir(save_dir)
        return _result(source, save_dir, 0)
    from .bse_risk_event_scraper import run as run_bse
    from .csrc_risk_event_scraper import run as run_csrc
    from .sse_risk_event_scraper import run as run_sse
    from .szse_risk_event_scraper import run as run_szse

    scraper = {"sse": run_sse, "szse": run_szse, "bse": run_bse, "csrc": run_csrc}.get(source)
    if scraper is None:
        raise ValueError(f"Unsupported risk-event source: {source}")
    return scraper(config)
