"""语料文本抽取 — PDF(fitz) / DOCX(python-docx) / TXT / MD.

对应原脚本 extractTextFromPdf（pdfjs → PyMuPDF，项目已验证 CJK 支持）。
全部为同步函数，服务层通过 asyncio.to_thread 调用。
"""

from __future__ import annotations

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

SUPPORTED_SUFFIXES = {".pdf", ".txt", ".md", ".docx"}

# 单文件文本上限（字符）——防止超长文档拖垮分块与提示词
MAX_TEXT_CHARS = 400_000


def _decode_text(content: bytes) -> str:
    """txt/md 解码：UTF-8 优先，GB 系兜底。"""
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    return content.decode("utf-8", errors="replace")


def _extract_pdf(path: Path) -> tuple[str, int]:
    import fitz  # PyMuPDF

    pages: list[str] = []
    with fitz.open(path) as doc:
        for page in doc:
            pages.append(page.get_text())
    # 与原脚本一致：页间以空行连接
    return "\n\n".join(pages), len(pages)


def _extract_docx(path: Path) -> tuple[str, int]:
    import docx

    document = docx.Document(str(path))
    parts = [p.text for p in document.paragraphs]
    for table in document.tables:  # 表格文字也纳入（法规/公告常见表格）
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))
    return "\n".join(parts), 1


def extract_text(path: Path) -> dict:
    """抽取文件全文。

    返回 {text, pageCount, charCount, truncated}；
    不支持的后缀或解析失败抛 ValueError。
    """
    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_SUFFIXES:
        raise ValueError(f"不支持的文件类型 {suffix or '(无后缀)'}，仅支持 {' '.join(sorted(SUPPORTED_SUFFIXES))}")
    if not path.is_file():
        raise ValueError(f"文件不存在: {path}")

    if suffix == ".pdf":
        text, page_count = _extract_pdf(path)
    elif suffix == ".docx":
        text, page_count = _extract_docx(path)
    else:
        text = _decode_text(path.read_bytes())
        page_count = 1

    if not text.strip():
        raise ValueError("未抽取到任何文本（可能是扫描件或空文件）")

    truncated = len(text) > MAX_TEXT_CHARS
    if truncated:
        logger.warning("文件 %s 文本超长（%d 字符），截断至 %d", path.name, len(text), MAX_TEXT_CHARS)
        text = text[:MAX_TEXT_CHARS]

    return {
        "text": text,
        "pageCount": page_count,
        "charCount": len(text),
        "truncated": truncated,
    }
