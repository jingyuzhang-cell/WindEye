from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time
from typing import Iterable
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urldefrag, urlsplit, urlparse, urlunsplit
from urllib.request import Request, urlopen
from urllib.robotparser import RobotFileParser

from .config import CrawlConfig, SourceConfig
from .extractors import (
    content_hash,
    decode_bytes,
    extract_html,
    extract_pdf_text,
    guess_title_from_pdf_text,
    keyword_hits,
    normalize_text,
)


@dataclass
class CrawlStats:
    fetched: int = 0
    saved: int = 0
    skipped: int = 0
    errors: int = 0
    by_source: dict[str, dict[str, int]] = field(default_factory=dict)

    def bump(self, source: str, key: str, amount: int = 1) -> None:
        self.by_source.setdefault(source, {"fetched": 0, "saved": 0, "skipped": 0, "errors": 0})
        self.by_source[source][key] += amount
        setattr(self, key, getattr(self, key) + amount)


class CorpusCrawler:
    def __init__(self, config: CrawlConfig, output_dir: str | Path | None = None) -> None:
        self.config = config
        self.output_dir = Path(output_dir or config.output_dir)
        self.raw_dir = self.output_dir / "raw_files"
        self.corpus_path = self.output_dir / "corpus.jsonl"
        self.errors_path = self.output_dir / "errors.jsonl"
        self._robots: dict[str, RobotFileParser] = {}
        self._seen_urls: set[str] = set()
        self._seen_hashes: set[str] = set()

    def run(self, sources: Iterable[SourceConfig] | None = None, dry_run: bool = False) -> CrawlStats:
        selected_sources = list(sources or self.config.sources)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self._load_seen_records()

        stats = CrawlStats()
        for source in selected_sources:
            self._crawl_source(source, stats, dry_run=dry_run)
        return stats

    def _crawl_source(self, source: SourceConfig, stats: CrawlStats, dry_run: bool) -> None:
        queue: deque[tuple[str, int]] = deque((normalize_url(url), 0) for url in source.start_urls)
        queued = {url for url, _ in queue}
        fetched_for_source = 0

        while queue and fetched_for_source < source.max_pages:
            url, depth = queue.popleft()
            if url in self._seen_urls:
                stats.bump(source.name, "skipped")
                continue

            if not is_allowed_url(url, source):
                stats.bump(source.name, "skipped")
                continue

            if source.respect_robots and not self._can_fetch(url):
                self._write_error(source.name, url, "robots", "Blocked by robots.txt")
                stats.bump(source.name, "skipped")
                continue

            if dry_run:
                print(f"[dry-run] {source.name} depth={depth} {url}")
                self._seen_urls.add(url)
                stats.bump(source.name, "fetched")
                fetched_for_source += 1
                continue

            try:
                response = self._fetch(url)
                fetched_for_source += 1
                stats.bump(source.name, "fetched")
                self._seen_urls.add(url)

                record, links = self._process_response(source, url, response)
                if record:
                    self._write_record(record)
                    stats.bump(source.name, "saved")
                else:
                    stats.bump(source.name, "skipped")

                if depth < source.max_depth:
                    for link in links:
                        link = normalize_url(link)
                        if link not in queued and link not in self._seen_urls and is_allowed_url(link, source):
                            queue.append((link, depth + 1))
                            queued.add(link)

            except Exception as exc:  # noqa: BLE001
                stats.bump(source.name, "errors")
                self._write_error(source.name, url, exc.__class__.__name__, str(exc))

            time.sleep(max(0.0, source.delay_seconds))

    def _fetch(self, url: str) -> dict[str, object]:
        request = Request(
            url,
            headers={
                "User-Agent": self.config.user_agent,
                "Accept": "text/html,application/xhtml+xml,application/pdf;q=0.9,*/*;q=0.8",
            },
        )
        with urlopen(request, timeout=self.config.timeout_seconds) as response:
            return {
                "url": response.geturl(),
                "content_type": response.headers.get("Content-Type", ""),
                "body": response.read(),
            }

    def _process_response(
        self,
        source: SourceConfig,
        url: str,
        response: dict[str, object],
    ) -> tuple[dict[str, object] | None, list[str]]:
        final_url = normalize_url(str(response.get("url") or url))
        content_type = str(response.get("content_type") or "")
        body = bytes(response["body"])
        links: list[str] = []
        title = ""
        published_at = None
        text = ""
        raw_file = None

        if is_pdf_url(final_url, content_type):
            if self.config.save_raw_files:
                raw_file = self._save_raw_file(source.name, final_url, body, ".pdf")
            text = extract_pdf_text(body)
            title = guess_title_from_pdf_text(text) or Path(urlparse(final_url).path).name
        else:
            html = decode_bytes(body, content_type)
            article = extract_html(html, final_url)
            title = article.title
            text = article.text
            links = article.links
            published_at = article.published_at

        text = normalize_text(text)
        combined_for_filter = "\n".join(part for part in [title, text] if part)
        hits = keyword_hits(combined_for_filter, self.config.keywords)

        if len(text) < self.config.min_text_chars:
            return None, links
        if self.config.keywords and not hits:
            return None, links

        digest = content_hash(text)
        if digest in self._seen_hashes:
            return None, links
        self._seen_hashes.add(digest)

        record = {
            "id": f"{source.name}-{digest[:16]}",
            "source": source.name,
            "url": final_url,
            "title": title,
            "published_at": published_at,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "content_type": content_type,
            "char_count": len(text),
            "keywords_hit": hits,
            "text_hash": digest,
            "text": text,
        }
        if raw_file:
            record["raw_file"] = str(raw_file)
        return record, links

    def _can_fetch(self, url: str) -> bool:
        parsed = urlparse(url)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        parser = self._robots.get(robots_url)
        if parser is None:
            parser = RobotFileParser()
            parser.set_url(robots_url)
            try:
                parser.read()
            except (HTTPError, URLError, OSError):
                return True
            self._robots[robots_url] = parser
        return parser.can_fetch(self.config.user_agent, url)

    def _save_raw_file(self, source_name: str, url: str, body: bytes, suffix: str) -> Path:
        digest = content_hash(url)[:16]
        path = self.raw_dir / f"{source_name}-{digest}{suffix}"
        if not path.exists():
            path.write_bytes(body)
        return path

    def _write_record(self, record: dict[str, object]) -> None:
        with self.corpus_path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")

    def _write_error(self, source: str, url: str, error_type: str, message: str) -> None:
        payload = {
            "source": source,
            "url": url,
            "error_type": error_type,
            "message": message,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self.output_dir.mkdir(parents=True, exist_ok=True)
        with self.errors_path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(payload, ensure_ascii=False) + "\n")

    def _load_seen_records(self) -> None:
        if not self.corpus_path.exists():
            return
        with self.corpus_path.open("r", encoding="utf-8") as file:
            for line in file:
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                url = record.get("url")
                digest = record.get("text_hash")
                if isinstance(url, str):
                    self._seen_urls.add(normalize_url(url))
                if isinstance(digest, str):
                    self._seen_hashes.add(digest)


def normalize_url(url: str) -> str:
    url = url.strip()
    url, _fragment = urldefrag(url)
    parts = urlsplit(url)
    if parts.scheme or parts.netloc:
        url = urlunsplit(
            (
                parts.scheme,
                parts.netloc,
                quote(parts.path, safe="/%"),
                quote(parts.query, safe="=&%"),
                "",
            )
        )
    return url


def is_pdf_url(url: str, content_type: str = "") -> bool:
    path = urlparse(url).path.lower()
    return path.endswith(".pdf") or "application/pdf" in content_type.lower()


def is_allowed_url(url: str, source: SourceConfig) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        return False

    netloc = parsed.netloc.lower()
    if not any(netloc == domain.lower() or netloc.endswith("." + domain.lower()) for domain in source.allowed_domains):
        return False

    if any(_pattern_match(pattern, url) for pattern in source.exclude_patterns):
        return False

    if source.include_patterns and not any(_pattern_match(pattern, url) for pattern in source.include_patterns):
        return False

    ignored_suffixes = (
        ".jpg",
        ".jpeg",
        ".png",
        ".gif",
        ".webp",
        ".svg",
        ".css",
        ".js",
        ".ico",
        ".zip",
        ".rar",
        ".7z",
        ".mp4",
        ".mp3",
        ".xlsx",
        ".xls",
        ".doc",
        ".docx",
        ".ppt",
        ".pptx",
    )
    return not parsed.path.lower().endswith(ignored_suffixes)


def _pattern_match(pattern: str, url: str) -> bool:
    if not pattern:
        return False
    try:
        return re.search(pattern, url, flags=re.IGNORECASE) is not None
    except re.error:
        return pattern.lower() in url.lower()
