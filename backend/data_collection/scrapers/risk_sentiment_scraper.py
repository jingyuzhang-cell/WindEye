"""Financial risk-sentiment scraper for public news pages."""

from __future__ import annotations

import os
import re
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from .risk_event_scraper import DATA_DIR
from .utils import safe_filename

def _list_page_url(page: int) -> str:
    return "https://finance.stockstar.com/list/1221.shtml" if page <= 1 else f"https://finance.stockstar.com/list/1221_{page}.shtml"


def _fetch(url: str) -> str:
    response = requests.get(url, timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    response.raise_for_status()
    response.encoding = response.apparent_encoding or response.encoding
    return response.text


def _is_article_url(url: str, domain: str = "stockstar.com") -> bool:
    if not url or url.startswith(("javascript:", "#")):
        return False
    parsed = urlparse(url)
    return (not parsed.netloc or domain in parsed.netloc) and bool(re.search(r"/(?:news|finance)/.*\.shtml(?:$|\?)", parsed.path))


def _extract_links(html: str, base_url: str) -> list[str]:
    domain = urlparse(base_url).netloc.removeprefix("www.")
    seen: set[str] = set()
    links: list[str] = []
    for anchor in BeautifulSoup(html, "html.parser").find_all("a", href=True):
        url = urljoin(base_url, anchor["href"])
        if _is_article_url(url, domain) and url not in seen:
            seen.add(url)
            links.append(url)
    return links


def _parse_article(html: str) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    for node in soup(["script", "style", "noscript"]):
        node.decompose()
    heading = soup.find("h1")
    og_title = soup.find("meta", attrs={"property": "og:title"})
    title = heading.get_text(" ", strip=True) if heading else ""
    if not title and og_title:
        title = str(og_title.get("content") or "").strip()
    if not title and soup.title:
        title = soup.title.get_text(" ", strip=True).split(" - ")[0]
    container = soup.select_one(".article_content, .article-content, #article-content, article")
    return title, container.get_text("\n", strip=True) if container else ""


def _save_article(title: str, body: str, url: str, save_dir: str) -> str:
    os.makedirs(save_dir, exist_ok=True)
    path = os.path.join(save_dir, safe_filename(title or "untitled") + ".txt")
    Path(path).write_text(f"标题：{title}\n来源：{url}\n\n{body}\n", encoding="utf-8")
    return path


def run_risk_sentiment_scraper(config: dict) -> dict:
    source = str(config.get("source") or "stockstar").lower()
    max_pages = max(0, min(int(config.get("max_pages", 5) or 0), 50))
    max_files = max(0, int(config.get("max_files", 0) or 0))
    save_dir = os.path.join(DATA_DIR, "risk_sentiment", source)
    os.makedirs(save_dir, exist_ok=True)
    downloaded = 0
    if source != "stockstar" or max_pages == 0:
        return {"source": source, "files_downloaded": 0, "records": 0, "save_dir": save_dir}
    for page in range(1, max_pages + 1):
        page_url = _list_page_url(page)
        for url in _extract_links(_fetch(page_url), page_url):
            if max_files and downloaded >= max_files:
                break
            title, body = _parse_article(_fetch(url))
            if title and body:
                _save_article(title, body, url, save_dir)
                downloaded += 1
        if max_files and downloaded >= max_files:
            break
    return {"source": source, "files_downloaded": downloaded, "records": downloaded, "save_dir": save_dir}

