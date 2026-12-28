from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from html.parser import HTMLParser
import re
from typing import Iterable
from urllib.parse import urljoin


SKIP_TAGS = {
    "script",
    "style",
    "noscript",
    "svg",
    "canvas",
    "form",
    "select",
    "nav",
    "header",
    "footer",
    "aside",
    "menu",
}
VOID_TAGS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}
TEXT_TAGS = {
    "title",
    "h1",
    "h2",
    "h3",
    "h4",
    "p",
    "li",
    "blockquote",
    "figcaption",
    "td",
    "th",
}
DATE_KEYS = {
    "article:published_time",
    "pubdate",
    "publishdate",
    "publish_time",
    "date",
    "sailthru.date",
}
TITLE_KEYS = {"og:title", "twitter:title", "title"}
DESCRIPTION_KEYS = {"description", "og:description", "twitter:description"}
SCRIPT_LINK_PATTERN = re.compile(
    r"""["'](?P<href>(?:(?:https?:)?//|\.{1,2}/|/)[^"']+\.(?:pdf|shtml|html?)(?:\?[^"']*)?)["']""",
    flags=re.IGNORECASE,
)
SKIP_ATTR_PATTERNS = (
    "nav",
    "menu",
    "header",
    "footer",
    "breadcrumb",
    "crumb",
    "sidebar",
    "search",
    "share",
    "copyright",
    "toolbar",
    "pagination",
    "pagebar",
)


@dataclass(frozen=True)
class ExtractedArticle:
    title: str
    text: str
    links: list[str]
    published_at: str | None = None
    description: str | None = None


class ArticleHTMLParser(HTMLParser):
    def __init__(self, base_url: str) -> None:
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.links: list[str] = []
        self.lines: list[tuple[str, str]] = []
        self.title_candidates: list[str] = []
        self.meta: dict[str, str] = {}
        self._skip_depth = 0
        self._stack: list[tuple[str, list[str]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        attr_map = {key.lower(): value for key, value in attrs if key and value}

        if self._skip_depth:
            if tag not in VOID_TAGS:
                self._skip_depth += 1
            return

        if tag in SKIP_TAGS or should_skip_by_attrs(attr_map):
            if tag not in VOID_TAGS:
                self._skip_depth += 1
            return

        if tag == "a":
            href = attr_map.get("href")
            if href:
                self.links.append(urljoin(self.base_url, href.strip()))

        if tag == "meta":
            self._handle_meta(attr_map)

        if self._skip_depth == 0 and tag in TEXT_TAGS:
            self._stack.append((tag, []))

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if self._skip_depth:
            self._skip_depth -= 1
            return

        if not self._stack:
            return

        if self._stack[-1][0] == tag:
            current_tag, chunks = self._stack.pop()
            text = normalize_text(" ".join(chunks))
            if text:
                self.lines.append((current_tag, text))
                if current_tag in {"h1", "title"}:
                    self.title_candidates.append(text)

    def handle_data(self, data: str) -> None:
        if self._skip_depth or not self._stack:
            return
        text = data.strip()
        if text:
            self._stack[-1][1].append(text)

    def _handle_meta(self, attrs: dict[str, str]) -> None:
        key = attrs.get("property") or attrs.get("name") or attrs.get("itemprop")
        content = attrs.get("content")
        if not key or not content:
            return
        self.meta[key.strip().lower()] = content.strip()


def extract_html(html: str, base_url: str) -> ExtractedArticle:
    parser = ArticleHTMLParser(base_url)
    parser.feed(html)

    h1_candidates = [text for tag, text in parser.lines if tag == "h1"]
    title_tag_candidates = [text for tag, text in parser.lines if tag == "title"]
    title = first_non_empty(
        h1_candidates,
        [parser.meta.get(key, "") for key in TITLE_KEYS],
        title_tag_candidates,
    )
    description = first_non_empty([parser.meta.get(key, "") for key in DESCRIPTION_KEYS])
    published_at = first_non_empty([parser.meta.get(key, "") for key in DATE_KEYS]) or None

    lines = _dedupe_preserving_order(text for _, text in parser.lines)
    text = normalize_text("\n".join(lines))

    script_links = [urljoin(base_url, match.group("href")) for match in SCRIPT_LINK_PATTERN.finditer(html)]

    return ExtractedArticle(
        title=title,
        text=text,
        links=_dedupe_preserving_order([*parser.links, *script_links]),
        published_at=published_at,
        description=description or None,
    )


def extract_pdf_text(pdf_bytes: bytes) -> str:
    text = _extract_pdf_text_pymupdf(pdf_bytes)
    if text:
        return normalize_text(text)
    return _extract_pdf_text_pypdf(pdf_bytes)


def _extract_pdf_text_pymupdf(pdf_bytes: bytes) -> str:
    try:
        import fitz
    except ImportError:
        return ""

    with fitz.open(stream=pdf_bytes, filetype="pdf") as document:
        return "\n".join(page.get_text() for page in document)


def _extract_pdf_text_pypdf(pdf_bytes: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        return ""

    from io import BytesIO

    reader = PdfReader(BytesIO(pdf_bytes))
    pages = []
    for page in reader.pages:
        pages.append(page.extract_text() or "")
    return normalize_text("\n".join(pages))


def decode_bytes(content: bytes, content_type: str | None = None) -> str:
    encodings = []
    meta_charset = _detect_meta_charset(content)
    if meta_charset:
        encodings.append(meta_charset)
    if content_type:
        match = re.search(r"charset=([\w.-]+)", content_type, flags=re.IGNORECASE)
        if match:
            encodings.append(match.group(1))
    encodings.extend(["utf-8", "gb18030", "big5"])

    for encoding in _dedupe_preserving_order(encodings):
        try:
            return content.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue
    return content.decode("utf-8", errors="replace")


def normalize_text(text: str) -> str:
    text = text.replace("\u3000", " ")
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    lines = [line.strip() for line in text.splitlines()]
    lines = [line for line in lines if line]
    return "\n".join(lines).strip()


def content_hash(text: str) -> str:
    return sha256(normalize_text(text).encode("utf-8")).hexdigest()


def keyword_hits(text: str, keywords: Iterable[str]) -> list[str]:
    haystack = text.lower()
    hits = []
    for keyword in keywords:
        item = keyword.strip()
        if item and item.lower() in haystack:
            hits.append(item)
    return hits


def guess_title_from_pdf_text(text: str) -> str:
    lines = [line.strip() for line in normalize_text(text).splitlines() if line.strip()]
    if not lines:
        return ""

    title_keywords = ("报告", "研究", "策略", "投顾", "投资", "市场", "专题", "周报", "月报", "年报")
    candidates = [
        line
        for line in lines[:12]
        if 4 <= len(line) <= 80 and any(keyword in line for keyword in title_keywords)
    ]
    if candidates:
        return candidates[0]

    for line in lines[:8]:
        if 4 <= len(line) <= 80 and not line.isdigit():
            return line
    return ""


def first_non_empty(*groups: Iterable[str | None]) -> str:
    for group in groups:
        for value in group:
            if value and value.strip():
                return normalize_text(value)
    return ""


def should_skip_by_attrs(attrs: dict[str, str]) -> bool:
    marker = " ".join(
        value.lower()
        for key, value in attrs.items()
        if key in {"class", "id", "role", "aria-label"}
    )
    return any(pattern in marker for pattern in SKIP_ATTR_PATTERNS)


def _detect_meta_charset(content: bytes) -> str | None:
    head = content[:8192]
    patterns = [
        rb"<meta[^>]+charset=[\"']?\s*([a-zA-Z0-9._-]+)",
        rb"content-type[^>]+charset=([a-zA-Z0-9._-]+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, head, flags=re.IGNORECASE)
        if match:
            try:
                return match.group(1).decode("ascii", errors="ignore")
            except UnicodeDecodeError:
                return None
    return None


def _dedupe_preserving_order(items: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        normalized = item.strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result
