"""Shared browser and download utilities for scrapers."""

from __future__ import annotations

import atexit
import functools
import logging
import os
import platform
import re
import shutil
import socket
import subprocess
import time
from html import unescape
from typing import Optional, Set
from urllib.parse import urlparse

import requests
from selenium import webdriver
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.webdriver.edge.service import Service as EdgeService
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

logger = logging.getLogger(__name__)

BROWSER_ORDER = os.getenv("SCRAPER_BROWSER", "edge,chrome").split(",")
DEFAULT_HEADERS = {
    "User-Agent": os.getenv(
        "SCRAPER_USER_AGENT",
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
        ),
    ),
    "Accept": "application/pdf,application/octet-stream;q=0.9,*/*;q=0.8",
}


# ── Driver locating ────────────────────────────────────────────────────

def _find_edge_driver() -> Optional[str]:
    """Find msedgedriver: env var > project dir > PATH."""
    explicit = os.getenv("EDGEDRIVER_PATH", "")
    if explicit and os.path.isfile(explicit):
        return explicit
    driver_dir = os.path.dirname(__file__)
    candidates = [
        os.path.join(driver_dir, "edgedriver-win64", "msedgedriver.exe"),
        os.path.join(driver_dir, "edgedriver-linux64", "msedgedriver"),
        os.path.join(driver_dir, "edgedriver", "msedgedriver.exe"),
        os.path.join(driver_dir, "edgedriver", "msedgedriver"),
    ]
    for project in candidates:
        if os.path.isfile(project):
            return project
    return shutil.which("msedgedriver")


def _find_chrome_driver() -> Optional[str]:
    """Find chromedriver: env var > project dir > PATH."""
    explicit = os.getenv("CHROMEDRIVER_PATH", "")
    if explicit and os.path.isfile(explicit):
        return explicit
    driver_dir = os.path.dirname(__file__)
    candidates = [
        os.path.join(driver_dir, "chromedriver-win64", "chromedriver-win64", "chromedriver.exe"),
        os.path.join(driver_dir, "chromedriver-win64", "chromedriver.exe"),
        os.path.join(driver_dir, "chromedriver-linux64", "chromedriver"),
        os.path.join(driver_dir, "chromedriver", "chromedriver.exe"),
        os.path.join(driver_dir, "chromedriver", "chromedriver"),
    ]
    for project in candidates:
        if os.path.isfile(project):
            return project
    return shutil.which("chromedriver")


# ── Anti-detection ────────────────────────────────────────────────────

def _add_anti_detection(driver: webdriver.Chrome | webdriver.Edge) -> None:
    """Hide webdriver-specific JS properties to work around bot detection.

    Chinese exchange websites (szse.cn, sse.com.cn, bse.cn) aggressively
    detect headless / automated browsers.  This patch hides all known
    Selenium / WebDriver markers before any page script runs.
    """
    script = r"""
        // 1) Kill navigator.webdriver — most common tell
        Object.defineProperty(navigator, 'webdriver', {
            get: () => undefined,
            configurable: true,
        });

        // 2) Fake the Chrome runtime so sites that check window.chrome
        //    don't bail out.
        window.chrome = {
            runtime: {},
            loadTimes: function() {},
            csi: function() {},
            app: {},
        };

        // 3) Override the permissions API so query({name:'notifications'})
        //    resolves like a normal browser (not 'denied' instantly).
        const origQuery = window.navigator.permissions.query;
        window.navigator.permissions.query = function(parameters) {
            if (parameters.name === 'notifications') {
                return Promise.resolve({
                    state: Notification.permission,
                    onchange: null,
                });
            }
            return origQuery.call(this, parameters);
        };

        // 4) Spoof plugins / mimeTypes so fingerprinters see plausible values.
        Object.defineProperty(navigator, 'plugins', {
            get: () => [1, 2, 3, 4, 5],
            configurable: true,
        });
        Object.defineProperty(navigator, 'languages', {
            get: () => ['zh-CN', 'zh', 'en-US', 'en'],
            configurable: true,
        });
        Object.defineProperty(navigator, 'platform', {
            get: () => 'Win32',
            configurable: true,
        });

        // 5) Remove "Headless" from the user-agent string presented to JS.
        const originalUserAgent = navigator.userAgent;
        Object.defineProperty(navigator, 'userAgent', {
            get: () => originalUserAgent.replace(/HeadlessChrome/g, 'Chrome'),
            configurable: true,
        });

        // 6) Delete CDP-related properties sometimes left on window.
        delete window.cdc_adoQpoasnfa76pfcZLmcfl_Array;
        delete window.cdc_adoQpoasnfa76pfcZLmcfl_Promise;
        delete window.cdc_adoQpoasnfa76pfcZLmcfl_Proxy;
        delete window.cdc_adoQpoasnfa76pfcZLmcfl_Symbol;
        delete window.cdc_adoQpoasnfa76pfcZLmcfl_JSON;
    """
    try:
        driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {"source": script})
        logger.info("Anti-detection script injected successfully")
    except Exception as exc:
        logger.warning("Anti-detection injection failed (non-fatal): %s", exc)


def _build_download_prefs(download_dir: str) -> dict:
    """Return Edge-compatible download prefs dict."""
    os.makedirs(download_dir, exist_ok=True)
    return {
        "download.default_directory": os.path.abspath(download_dir),
        "download.prompt_for_download": False,
        "plugins.always_open_pdf_externally": True,
        "profile.default_content_setting_values.automatic_downloads": 1,
    }


def _server_default_headless() -> bool:
    raw = os.getenv("SCRAPER_HEADLESS", "").strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    if platform.system().lower() != "windows":
        return True
    return not bool(os.getenv("SESSIONNAME"))


def _headless_args() -> list[str]:
    return ["--headless=new", "--disable-dev-shm-usage"]


# ── Host 解析覆盖（智能 DNS 分区导致的错误解析修复）─────────────────
# 部分网络环境中内网 DNS 会把交易所域名解析到不可达 IP（TCP 超时）。
# 经公共 DoH 核对后把可达 IP 以 MAP 规则注入浏览器（SNI 仍为原域名，证书校验不受影响）。
# 可用环境变量 SCRAPER_HOST_OVERRIDES 覆盖/追加，格式: "域名=IP;域名2=IP2"。
_DEFAULT_HOST_OVERRIDES = {
    # 深交所主站（当前可达 IP，见 DoH 核对）
    "www.szse.cn": "114.94.127.138",
}


def _host_resolver_rules() -> str:
    """构建 Chromium --host-resolver-rules 参数值。"""
    overrides: dict[str, str] = dict(_DEFAULT_HOST_OVERRIDES)
    extra = os.getenv("SCRAPER_HOST_OVERRIDES", "")
    for part in extra.replace(";", ",").split(","):
        part = part.strip()
        if not part or "=" not in part:
            continue
        host, _, ip = part.partition("=")
        host, ip = host.strip(), ip.strip()
        if host and ip:
            overrides[host] = ip
    return ", ".join(f"MAP {host} {ip}" for host, ip in sorted(overrides.items()))


# ── Unified driver creation (Edge-first) ──────────────────────────────

def create_driver(
    download_dir: Optional[str] = None,
    headless: bool = False,
    page_load_timeout: float = 60.0,
) -> webdriver.Chrome | webdriver.Edge:
    """Auto-select browser: Edge > Chrome.  Use SCRAPER_BROWSER env to override.

    Edge is built into Windows Server — no extra install needed.
    """
    errors = []
    headless = headless or _server_default_headless()

    for browser in BROWSER_ORDER:
        browser = browser.strip().lower()
        try:
            if browser == "edge":
                return _create_edge_driver(download_dir, headless, page_load_timeout)
            elif browser == "chrome":
                return _create_chrome_driver(download_dir, headless, page_load_timeout)
        except Exception as e:
            errors.append(f"{browser}: {e}")
            logger.warning("Driver creation failed for %s: %s", browser, e)

    raise RuntimeError(
        f"无法创建任何浏览器 WebDriver。已尝试: {', '.join(b.strip() for b in BROWSER_ORDER)}\n"
        f"错误详情: {'; '.join(errors)}\n"
        f"Edge 为 Windows Server 默认浏览器，无需额外安装。"
    )


def _create_edge_driver(
    download_dir: Optional[str] = None,
    headless: bool = False,
    page_load_timeout: float = 60.0,
) -> webdriver.Edge:
    """Create Edge WebDriver with consistent options and anti-detection.

    Chinese exchange websites (szse.cn, sse.com.cn, bse.cn) are
    aggressively bot-protected.  These options are tuned to make the
    browser look as human as possible.
    """
    options = webdriver.EdgeOptions()
    options.add_argument("--window-size=1920,1080")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--ignore-certificate-errors")
    options.add_argument("--ignore-ssl-errors")
    options.add_argument("--disable-features=TranslateUI")
    options.add_argument("--disable-sync")
    options.add_argument("--disable-default-apps")
    options.add_argument("--disable-extensions")
    # Disable the "Chrome is being controlled by automated software" infobar
    options.add_argument("--disable-infobars")
    # 交易所域名解析覆盖（部分网络 DNS 解析到不可达 IP）
    host_rules = _host_resolver_rules()
    if host_rules:
        options.add_argument(f"--host-resolver-rules={host_rules}")

    # Realistic Edge 150 User-Agent matching the installed browser version
    edge_ua = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36 Edg/150.0.0.0"
    )
    if headless:
        for arg in _headless_args():
            options.add_argument(arg)
    options.add_argument(f"--user-agent={edge_ua}")

    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)

    if download_dir:
        options.add_experimental_option("prefs", _build_download_prefs(download_dir))

    driver_path = _find_edge_driver()
    if driver_path:
        logger.info("Using msedgedriver at: %s", driver_path)
        driver = webdriver.Edge(service=EdgeService(driver_path), options=options)
    else:
        logger.info("msedgedriver not found, trying selenium auto-discovery...")
        driver = webdriver.Edge(options=options)

    _add_anti_detection(driver)
    driver.set_page_load_timeout(page_load_timeout)
    _patch_navigator_webdriver(driver)
    return driver


def _create_chrome_driver(
    download_dir: Optional[str] = None,
    headless: bool = False,
    page_load_timeout: float = 60.0,
) -> webdriver.Chrome:
    """Create Chrome WebDriver with consistent options and anti-detection."""
    options = webdriver.ChromeOptions()
    options.add_argument("--window-size=1920,1080")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--ignore-certificate-errors")
    options.add_argument("--ignore-ssl-errors")
    options.add_argument("--disable-features=TranslateUI")
    options.add_argument("--disable-sync")
    options.add_argument("--disable-default-apps")
    options.add_argument("--disable-extensions")
    options.add_argument("--disable-infobars")
    # 交易所域名解析覆盖（部分网络 DNS 解析到不可达 IP）
    host_rules = _host_resolver_rules()
    if host_rules:
        options.add_argument(f"--host-resolver-rules={host_rules}")

    chrome_ua = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36"
    )
    if headless:
        for arg in _headless_args():
            options.add_argument(arg)
    options.add_argument(f"--user-agent={chrome_ua}")

    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)

    if download_dir:
        options.add_experimental_option("prefs", _build_download_prefs(download_dir))

    driver_path = _find_chrome_driver()
    if driver_path:
        logger.info("Using chromedriver at: %s", driver_path)
        driver = webdriver.Chrome(service=ChromeService(driver_path), options=options)
    else:
        logger.info("chromedriver not found, trying selenium auto-discovery...")
        driver = webdriver.Chrome(options=options)

    _add_anti_detection(driver)
    driver.set_page_load_timeout(page_load_timeout)
    return driver


def _patch_navigator_webdriver(driver) -> None:
    """Patch navigator.webdriver to avoid detection (Edge-specific)."""
    script = "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
    try:
        driver.execute_script(script)
    except Exception:
        pass


def navigate_with_retry(
    driver,
    url: str,
    max_attempts: int = 3,
    base_delay: float = 3.0,
    page_load_timeout: float = 60.0,
) -> bool:
    """Navigate to *url* with exponential-backoff retry on network errors.

    Chinese exchange websites (szse.cn, sse.com.cn, bse.cn) are
    occasionally flaky or aggressively throttle automated clients.
    This helper retries on ``WebDriverException`` including
    ``net::ERR_CONNECTION_CLOSED`` and ``net::ERR_TIMED_OUT``.
    """
    from selenium.common.exceptions import WebDriverException, TimeoutException as SeleniumTimeout

    driver.set_page_load_timeout(page_load_timeout)
    for attempt in range(1, max_attempts + 1):
        try:
            driver.get(url)
            logger.info("Page loaded successfully: %s (attempt %d)", url, attempt)
            return True
        except SeleniumTimeout:
            logger.warning("Page load timed out for %s (attempt %d/%d)", url, attempt, max_attempts)
            if attempt < max_attempts:
                delay = base_delay * (2 ** (attempt - 1))
                time.sleep(delay)
                driver.set_page_load_timeout(page_load_timeout + attempt * 30)
        except WebDriverException as exc:
            msg = str(exc)
            logger.warning(
                "Page load failed for %s (attempt %d/%d): %s",
                url, attempt, max_attempts, msg[:200],
            )
            if attempt < max_attempts:
                delay = base_delay * (2 ** (attempt - 1))
                time.sleep(delay)
                # Increase timeout each retry for slow sites
                driver.set_page_load_timeout(page_load_timeout + attempt * 30)

    logger.error("All %d page-load attempts failed for %s", max_attempts, url)
    return False


# ── CDP-based driver (real browser TLS fingerprint) ────────────────────

# Track child processes for cleanup
_cdp_processes: list[subprocess.Popen] = []


def _cleanup_cdp_processes() -> None:
    """Kill all CDP-launched Chrome processes on exit."""
    for proc in _cdp_processes:
        try:
            proc.kill()
        except Exception:
            pass


atexit.register(_cleanup_cdp_processes)


def _find_chrome_binary() -> str:
    """Find a Chrome/Chromium/Edge executable for CDP launching.

    Chinese exchange websites (szse.cn) perform JA3/JA4 TLS fingerprinting
    and block WebDriver-initiated connections.  Launching Chrome ourselves
    and then attaching via the remote-debugging port gives us a real
    browser TLS stack that passes these checks.
    """
    candidates: list[str] = []
    system = platform.system().lower()

    if system == "windows":
        candidates = [
            os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
            os.path.expandvars(r"%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"),
            os.path.expandvars(r"%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"),
        ]
    elif system == "linux":
        candidates = [
            "/usr/bin/google-chrome",
            "/usr/bin/google-chrome-stable",
            "/usr/bin/chromium",
            "/usr/bin/chromium-browser",
            "/usr/bin/microsoft-edge",
            "/snap/bin/chromium",
            "/snap/bin/chromium/chromium",
        ]
    else:
        candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        ]

    for p in candidates:
        if p and os.path.isfile(p):
            return p

    # Path search as last resort
    for name in ("google-chrome", "chrome", "chromium", "chromium-browser", "microsoft-edge", "msedge"):
        found = shutil.which(name)
        if found:
            return found

    raise RuntimeError(
        "Chrome/Chromium/Edge browser not found. "
        "Install Google Chrome or set CHROME_BIN environment variable."
    )


def _find_free_port() -> int:
    """Find an available TCP port on localhost."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def create_cdp_driver(
    download_dir: str | None = None,
    headless: bool = False,
    page_load_timeout: float = 60.0,
) -> webdriver.Chrome:
    """Launch a real Chrome browser and connect via CDP remote-debugging port.

    This is THE solution for websites that use JA3/JA4 TLS fingerprinting
    (e.g. szse.cn).  By launching Chrome ourselves — NOT through WebDriver —
    the TLS ClientHello is indistinguishable from a normal user's browser.
    Selenium then attaches to the already-running instance via
    ``debuggerAddress``.

    Returns a standard ``webdriver.Chrome`` instance.  The child process is
    tracked and killed automatically on Python exit.
    """
    chrome_bin = os.getenv("CHROME_BIN") or _find_chrome_binary()
    debug_port = _find_free_port()

    # Use a temp user-data-dir so we don't collide with the user's real profile.
    user_data_dir = os.path.join(
        os.path.dirname(__file__), ".cdp-profile-{}".format(os.getpid())
    )
    os.makedirs(user_data_dir, exist_ok=True)

    args: list[str] = [
        chrome_bin,
        f"--remote-debugging-port={debug_port}",
        f"--user-data-dir={user_data_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--no-service-autorun",
        "--disable-background-networking",
        "--disable-sync",
        "--disable-default-apps",
        "--disable-extensions",
        "--disable-features=TranslateUI",
        "--disable-blink-features=AutomationControlled",
        "--window-size=1920,1080",
        "--ignore-certificate-errors",
        "--ignore-ssl-errors",
        "--disable-infobars",
    ]
    # 交易所域名解析覆盖（部分网络 DNS 解析到不可达 IP）
    host_rules = _host_resolver_rules()
    if host_rules:
        args.append(f"--host-resolver-rules={host_rules}")

    if headless:
        args.append("--headless=new")

    logger.info("Launching Chrome via CDP: %s (port=%s)", chrome_bin, debug_port)
    proc = subprocess.Popen(
        args,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    _cdp_processes.append(proc)

    # Wait for Chrome to start and bind the debug port.
    deadline = time.time() + 30
    while time.time() < deadline:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            s.settimeout(0.5)
            s.connect(("127.0.0.1", debug_port))
            s.close()
            break
        except (ConnectionRefusedError, OSError):
            s.close()
            time.sleep(0.3)
    else:
        proc.kill()
        raise RuntimeError(f"Chrome did not start within 30 s (port {debug_port})")

    # Detect whether we launched Chrome or Edge — Selenium needs the
    # matching driver (Chromedriver can't attach to Edge, and vice-versa).
    chrome_bin_lower = os.path.basename(chrome_bin).lower()
    is_edge = "edge" in chrome_bin_lower or "msedge" in chrome_bin_lower

    if is_edge:
        options = webdriver.EdgeOptions()
        options.add_experimental_option("debuggerAddress", f"127.0.0.1:{debug_port}")
        if download_dir:
            options.add_experimental_option("prefs", _build_download_prefs(download_dir))

        edge_driver_path = _find_edge_driver()
        if edge_driver_path:
            driver = webdriver.Edge(service=EdgeService(edge_driver_path), options=options)
        else:
            logger.info("msedgedriver not found, trying selenium auto-discovery...")
            driver = webdriver.Edge(options=options)
    else:
        options = webdriver.ChromeOptions()
        options.add_experimental_option("debuggerAddress", f"127.0.0.1:{debug_port}")
        if download_dir:
            options.add_experimental_option("prefs", _build_download_prefs(download_dir))

        driver_path = _find_chrome_driver()
        if driver_path:
            driver = webdriver.Chrome(service=ChromeService(driver_path), options=options)
        else:
            driver = webdriver.Chrome(options=options)

    driver.set_page_load_timeout(page_load_timeout)

    # Inject anti-detection into the CDP-connected browser.
    _add_anti_detection(driver)

    # Store references so the caller can clean up explicitly.
    driver._cdp_proc = proc  # type: ignore[attr-defined]
    driver._cdp_port = debug_port  # type: ignore[attr-defined]
    driver._cdp_user_data_dir = user_data_dir  # type: ignore[attr-defined]

    logger.info("CDP driver ready — real browser TLS on port %s (browser=%s)", debug_port, "Edge" if is_edge else "Chrome")
    return driver


def quit_cdp_driver(driver) -> None:
    """Gracefully quit a CDP-launched driver and kill the browser process."""
    try:
        driver.quit()
    except Exception:
        pass
    proc = getattr(driver, "_cdp_proc", None)
    if proc:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
        if proc in _cdp_processes:
            _cdp_processes.remove(proc)
    # Clean up temp user-data-dir
    user_data_dir = getattr(driver, "_cdp_user_data_dir", None)
    if user_data_dir and os.path.isdir(user_data_dir):
        try:
            shutil.rmtree(user_data_dir, ignore_errors=True)
        except Exception:
            pass


# Backward-compatible alias — scrapers should migrate to create_driver()
create_chrome_driver = _create_chrome_driver


# ── Download helpers ──────────────────────────────────────────────────────

def wait_for_downloads(
    directory: str,
    timeout: int = 60,
    poll_interval: float = 1.0,
) -> bool:
    """Wait until no .crdownload or .tmp files exist in *directory*."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        downloading = any(
            name.lower().endswith((".crdownload", ".tmp"))
            for name in os.listdir(directory)
        )
        if not downloading:
            return True
        time.sleep(poll_interval)
    return False


def wait_for_new_file(
    directory: str,
    before_files: Set[str],
    timeout: int = 45,
    poll_interval: float = 1.0,
) -> Optional[str]:
    """Wait for a new, fully-downloaded file (>1KB) to appear.

    Returns the absolute path of the newest file, or None on timeout.
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            current = set(os.listdir(directory))
        except FileNotFoundError:
            time.sleep(poll_interval)
            continue

        new_files = current - before_files
        done = []
        for name in new_files:
            low = name.lower()
            if low.endswith((".crdownload", ".tmp")):
                continue
            full = os.path.join(directory, name)
            if os.path.isfile(full) and os.path.getsize(full) > 1024:
                done.append(full)

        if done:
            done.sort(key=lambda p: os.path.getmtime(p), reverse=True)
            return done[0]

        time.sleep(poll_interval)
    return None


def safe_filename(title: str, max_len: int = 120) -> str:
    """Sanitize a string into a safe filename."""
    title = unescape(title or "").strip()
    title = re.sub(r'[\\/:*?"<>|]', "", title)
    title = " ".join(title.split())
    if not title:
        title = "untitled"
    if len(title) > max_len:
        title = title[:max_len].rstrip()
    return title


def safe_pdf_name(title: str, max_len: int = 120) -> str:
    """Sanitize a title into a safe .pdf filename."""
    name = safe_filename(title, max_len)
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    return name


def download_pdf(
    url: str,
    output_path: str,
    timeout: int = 60,
    headers: Optional[dict[str, str]] = None,
    cookies: Optional[dict[str, str]] = None,
    referer: str = "",
) -> bool:
    """Download a PDF directly as a fallback when browser-triggered downloads fail."""
    if not url:
        return False
    final_headers = dict(DEFAULT_HEADERS)
    if headers:
        final_headers.update(headers)
    if referer:
        final_headers["Referer"] = referer
    try:
        with requests.get(
            url,
            headers=final_headers,
            cookies=cookies,
            timeout=timeout,
            stream=True,
            allow_redirects=True,
        ) as resp:
            resp.raise_for_status()
            content_type = (resp.headers.get("Content-Type") or "").lower()
            if "pdf" not in content_type and not urlparse(resp.url).path.lower().endswith(".pdf"):
                logger.warning("download_pdf: non-pdf response for %s content-type=%s", url, content_type)
            os.makedirs(os.path.dirname(output_path), exist_ok=True)
            with open(output_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=65536):
                    if chunk:
                        f.write(chunk)
        if is_valid_pdf(output_path, min_size=1024):
            return True
        logger.warning(
            "download_pdf: invalid PDF payload for %s content-type=%s size=%s",
            url,
            content_type,
            os.path.getsize(output_path) if os.path.exists(output_path) else 0,
        )
        try:
            os.remove(output_path)
        except OSError:
            pass
        return False
    except Exception as exc:
        logger.warning("download_pdf failed for %s: %s", url, exc)
        try:
            if os.path.exists(output_path):
                os.remove(output_path)
        except OSError:
            pass
        return False


def is_valid_pdf(path: str, min_size: int = 1024) -> bool:
    """Check if a file exists, has minimum size, and starts with PDF magic bytes."""
    if not os.path.isfile(path) or os.path.getsize(path) < min_size:
        return False
    try:
        with open(path, "rb") as f:
            magic = f.read(4)
        return magic == b"%PDF"
    except OSError:
        return False


def load_existing_pdf_names(*directories: str) -> Set[str]:
    """Collect lowercase .pdf basenames (>1KB) from one or more directories."""
    names: Set[str] = set()
    for d in directories:
        if not d or not os.path.isdir(d):
            continue
        try:
            for name in os.listdir(d):
                if name.lower().endswith(".pdf") and os.path.getsize(os.path.join(d, name)) > 1024:
                    names.add(name.lower())
        except OSError:
            pass
    return names


def ensure_dir(*paths: str) -> None:
    """Create directories if they don't exist."""
    for p in paths:
        os.makedirs(p, exist_ok=True)


# ── Scraper robustness helpers ──────────────────────────────────────────────

def find_with_fallback(
    driver: webdriver.Chrome,
    xpath_candidates: list[tuple[str, str]],
    timeout: float = 5.0,
):
    """Try multiple XPath selectors, returning (element, matched_description, xpath).

    Returns (None, None, None) if none matched.
    """
    for desc, xpath in xpath_candidates:
        try:
            elem = WebDriverWait(driver, timeout).until(
                EC.presence_of_element_located((By.XPATH, xpath))
            )
            logger.info("Structure check: matched '%s' -> %s", desc, xpath)
            return elem, desc, xpath
        except Exception:
            continue
    logger.warning(
        "Structure change detected: none of %d selectors matched. Candidates: %s",
        len(xpath_candidates),
        [x[1] for x in xpath_candidates],
    )
    return None, None, None


def log_element_failure(
    scraper_logger,
    page_label: str,
    element_desc: str,
    xpath: str = "",
    exception: Exception | None = None,
    page_url: str = "",
) -> None:
    """Structured logging for element-not-found or interaction failures."""
    scraper_logger.error(
        "Scraper element failure: page=%s element=%s xpath=%s url=%s error=%s",
        page_label,
        element_desc,
        xpath,
        page_url,
        str(exception) if exception else "unknown",
    )


def retry_on_network_error(max_attempts: int = 3, base_delay: float = 2.0):
    """Decorator: retry function on network-related exceptions with exponential backoff."""
    NETWORK_ERRORS = (
        requests.ConnectionError,
        requests.Timeout,
        requests.HTTPError,
        ConnectionError,
        TimeoutError,
        OSError,
    )

    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            last_err = None
            for attempt in range(1, max_attempts + 1):
                try:
                    return func(*args, **kwargs)
                except NETWORK_ERRORS as e:
                    last_err = e
                    if attempt < max_attempts:
                        delay = base_delay * (2 ** (attempt - 1))
                        logger.warning(
                            "Retry %d/%d after %.1fs: %s - %s",
                            attempt, max_attempts, delay, func.__name__, e,
                        )
                        time.sleep(delay)
                except Exception:
                    raise
            raise last_err  # type: ignore[misc]

        return wrapper

    return decorator
