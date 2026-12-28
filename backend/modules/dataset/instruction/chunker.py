"""智能分块 — 移植自 IntelliData-Forge lib/chunking.ts（SmartChunker hybrid 路径）.

移植范围：TextAnalyzer 特征分析 / ChunkStrategyDecider 策略决策 /
fixed / sentence / heading 三种分块器 / scoreChunks 语义评分。
不移植：hierarchical_rl、Bandit 强化学习、CrossEncoder（按方案裁剪）。

原脚本 SmartChunker.chunk(text, 'hybrid') 的实际行为：'hybrid' 传入时
不做用户指定，而是走 autoDecide 自动决策，因此本模块入口为 smart_chunk(text)。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# ── 数据结构 ─────────────────────────────────────────────────────────────

DOC_TYPE_LABELS = {
    "technical_doc": "技术文档",
    "textbook": "教材",
    "article": "文章",
    "news": "新闻",
    "report": "报告",
    "conversation": "对话",
    "code_doc": "代码文档",
    "plain_text": "纯文本",
    "novel": "小说",
}

_SENTENCE_SPLIT = re.compile(r"([。！？!?；;]\s*)")
_WHITESPACE = re.compile(r"\s+")

_HEADING_MD = re.compile(r"^#{1,6}\s+")
_HEADING_ZH = re.compile(r"^第[一二三四五六七八九十百千万\d]+[章节篇部分条款]")
_HEADING_NUM = re.compile(r"^\d+[\.．、]\s+[^\d]")
_HEADING_ROMAN = re.compile(r"^[IVX]+[\.、]\s+")
_HEADING_CAPS = re.compile(r"^[A-Z][A-Z\s\-]{3,}$")


@dataclass
class TextFeatures:
    hasHeadings: bool
    headingCount: int
    headingDensity: float
    avgSentenceLength: float
    sentenceCount: int
    paragraphCount: int
    hasCodeBlocks: bool
    hasBulletPoints: bool
    hasNumberedList: bool
    chineseRatio: float
    englishRatio: float
    avgLineLength: float
    totalLength: int
    documentType: str
    confidence: float


@dataclass
class ChunkDecision:
    strategy: str  # fixed | sentence | heading
    reason: str
    confidence: float
    params: dict = field(default_factory=dict)
    features: TextFeatures | None = None


@dataclass
class Chunk:
    text: str
    index: int
    strategy: str
    startPos: int
    endPos: int
    heading: str = ""
    section: int | None = None
    semanticScore: float = 0.0


# ── 文本特征分析 ─────────────────────────────────────────────────────────

def _detect_heading_lines(lines: list[str]) -> list[int]:
    heading_indices: list[int] = []
    for i, raw in enumerate(lines):
        line = raw.strip()
        if not line:
            continue
        if _HEADING_MD.match(line):
            heading_indices.append(i)
            continue
        if _HEADING_ZH.match(line):
            heading_indices.append(i)
            continue
        if _HEADING_NUM.match(line) and len(line) < 100:
            heading_indices.append(i)
            continue
        if _HEADING_ROMAN.match(line) and len(line) < 100:
            heading_indices.append(i)
            continue
        if _HEADING_CAPS.match(line) and len(line) < 80:
            heading_indices.append(i)
            continue
        prev_empty = i == 0 or not lines[i - 1].strip()
        next_empty = i == len(lines) - 1 or not lines[i + 1].strip()
        if prev_empty and next_empty and 3 < len(line) < 50:
            heading_indices.append(i)
    return heading_indices


def _extract_sentences(text: str) -> list[str]:
    parts = _SENTENCE_SPLIT.split(text)
    sentences: list[str] = []
    for idx in range(0, len(parts), 2):
        content = parts[idx]
        tail = parts[idx + 1] if idx + 1 < len(parts) else ""
        seg = (content + tail).strip()
        if seg:
            sentences.append(seg)
    return sentences


def _infer_document_type(f: dict) -> tuple[str, float]:
    scores: dict[str, float] = {
        "technical_doc": 0, "textbook": 0, "article": 0, "news": 0,
        "report": 0, "conversation": 0, "code_doc": 0, "plain_text": 0, "novel": 0,
    }
    if f["hasHeadings"] and f["headingDensity"] > 0.05:
        scores["technical_doc"] += 30
    if f["hasCodeBlocks"]:
        scores["technical_doc"] += 25
    if f["hasNumberedList"]:
        scores["technical_doc"] += 15
    if f["englishRatio"] > 0.3:
        scores["technical_doc"] += 10
    if f["hasHeadings"] and f["headingDensity"] > 0.08:
        scores["textbook"] += 35
    if f["hasNumberedList"]:
        scores["textbook"] += 20
    if f["paragraphCount"] > 10:
        scores["textbook"] += 15
    if 30 < f["avgSentenceLength"] < 100:
        scores["textbook"] += 10
    if 5 < f["paragraphCount"] < 30:
        scores["article"] += 20
    if 20 < f["avgSentenceLength"] < 80:
        scores["article"] += 20
    if not f["hasCodeBlocks"] and not f["hasNumberedList"]:
        scores["article"] += 15
    if 0 < f["headingCount"] < 10:
        scores["article"] += 15
    if 15 < f["avgSentenceLength"] < 50:
        scores["news"] += 25
    if 3 < f["paragraphCount"] < 20:
        scores["news"] += 20
    if not f["hasCodeBlocks"] and not f["hasNumberedList"] and not f["hasBulletPoints"]:
        scores["news"] += 15
    if f["hasHeadings"] and f["headingDensity"] > 0.06:
        scores["report"] += 30
    if f["hasNumberedList"] or f["hasBulletPoints"]:
        scores["report"] += 20
    if f["paragraphCount"] > 15:
        scores["report"] += 15
    if f["avgSentenceLength"] < 30:
        scores["conversation"] += 20
    if f["avgLineLength"] < 50:
        scores["conversation"] += 20
    if not f["hasHeadings"]:
        scores["conversation"] += 10
    if f["hasCodeBlocks"]:
        scores["code_doc"] += 40
    if f["englishRatio"] > 0.5:
        scores["code_doc"] += 20
    if f["avgLineLength"] < 60:
        scores["code_doc"] += 10
    scores["plain_text"] = 10

    best_type = max(scores, key=lambda k: scores[k])
    max_score = scores[best_type]
    total = sum(scores.values())
    confidence = max_score / total if total > 0 else 0.5
    return best_type, confidence


def analyze_text(text: str) -> TextFeatures:
    lines = re.split(r"\r?\n", text)
    non_empty = [l for l in lines if l.strip()]
    headings = _detect_heading_lines(lines)
    has_headings = len(headings) > 0
    heading_density = len(headings) / len(non_empty) if non_empty else 0
    sentences = _extract_sentences(text)
    sentence_count = len(sentences)
    avg_sentence_length = (
        sum(len(s) for s in sentences) / sentence_count if sentence_count else 0
    )
    paragraphs = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    chinese_chars = len(re.findall(r"[一-龥]", text))
    english_chars = len(re.findall(r"[a-zA-Z]", text))
    total_chars = len(text)
    avg_line_length = (
        sum(len(l) for l in non_empty) / len(non_empty) if non_empty else 0
    )
    doc_type, confidence = _infer_document_type({
        "hasHeadings": has_headings,
        "headingCount": len(headings),
        "headingDensity": heading_density,
        "hasCodeBlocks": bool(re.search(r"```[\s\S]*?```|`[^`]+`", text)),
        "hasBulletPoints": bool(re.search(r"^\s*[-•*]\s+", text, re.M)),
        "hasNumberedList": bool(re.search(r"^\s*\d+[.)]\s+", text, re.M)),
        "avgSentenceLength": avg_sentence_length,
        "chineseRatio": chinese_chars / total_chars if total_chars else 0,
        "englishRatio": english_chars / total_chars if total_chars else 0,
        "paragraphCount": len(paragraphs),
        "avgLineLength": avg_line_length,
    })
    return TextFeatures(
        hasHeadings=has_headings,
        headingCount=len(headings),
        headingDensity=heading_density,
        avgSentenceLength=avg_sentence_length,
        sentenceCount=sentence_count,
        paragraphCount=len(paragraphs),
        hasCodeBlocks=bool(re.search(r"```[\s\S]*?```|`[^`]+`", text)),
        hasBulletPoints=bool(re.search(r"^\s*[-•*]\s+", text, re.M)),
        hasNumberedList=bool(re.search(r"^\s*\d+[.)]\s+", text, re.M)),
        chineseRatio=chinese_chars / total_chars if total_chars else 0,
        englishRatio=english_chars / total_chars if total_chars else 0,
        avgLineLength=avg_line_length,
        totalLength=total_chars,
        documentType=doc_type,
        confidence=confidence,
    )


# ── 策略决策 ─────────────────────────────────────────────────────────────

def _adaptive_chunk_size(features: TextFeatures) -> int:
    if features.avgSentenceLength < 30:
        return 800
    if features.avgSentenceLength < 60:
        return 1200
    if features.avgSentenceLength < 100:
        return 1500
    return 1800


def auto_decide(features: TextFeatures) -> ChunkDecision:
    if features.hasHeadings and features.headingDensity > 0.05 and features.headingCount >= 3:
        return ChunkDecision(
            strategy="heading",
            reason=(
                f"检测到 {features.headingCount} 个标题（密度 {features.headingDensity * 100:.1f}%），"
                "使用标题感知分块以保留文档结构"
            ),
            confidence=min(0.95, 0.6 + features.headingDensity * 5),
            params={
                "maxChars": _adaptive_chunk_size(features),
                "overlapChars": round(_adaptive_chunk_size(features) * 0.13),
            },
            features=features,
        )
    if (
        features.documentType in ("technical_doc", "textbook")
        and features.hasHeadings
        and features.headingCount >= 2
    ):
        return ChunkDecision(
            strategy="heading",
            reason=(
                f"识别为{DOC_TYPE_LABELS[features.documentType]}"
                f"（置信度 {features.confidence * 100:.0f}%），且包含 {features.headingCount} 个标题，"
                "使用标题感知分块"
            ),
            confidence=features.confidence * 0.9,
            params={"maxChars": 1500, "overlapChars": 180},
            features=features,
        )
    if features.sentenceCount > 5 and 15 < features.avgSentenceLength < 150:
        is_chinese = features.chineseRatio > 0.5
        return ChunkDecision(
            strategy="sentence",
            reason=(
                f"检测到 {features.sentenceCount} 个{'中文' if is_chinese else ''}句子"
                f"（平均长度 {features.avgSentenceLength:.0f} 字符），使用句子感知分块保持语义完整"
            ),
            confidence=0.75,
            params={
                "maxChars": 1000 if is_chinese else 1200,
                "overlapChars": 100 if is_chinese else 120,
            },
            features=features,
        )
    if features.documentType in ("news", "article"):
        return ChunkDecision(
            strategy="sentence",
            reason=(
                f"识别为{DOC_TYPE_LABELS[features.documentType]}"
                f"（置信度 {features.confidence * 100:.0f}%），使用句子感知分块"
            ),
            confidence=features.confidence * 0.85,
            params={"maxChars": 1000, "overlapChars": 120},
            features=features,
        )
    if features.documentType == "conversation" or features.avgLineLength < 40:
        return ChunkDecision(
            strategy="fixed",
            reason=(
                f"识别为{DOC_TYPE_LABELS[features.documentType]}，"
                f"平均行长度 {features.avgLineLength:.0f} 字符，使用固定长度分块"
            ),
            confidence=0.7,
            params={"chunkSize": 800, "overlap": 100},
            features=features,
        )
    if features.documentType == "code_doc" or features.hasCodeBlocks:
        return ChunkDecision(
            strategy="fixed",
            reason="检测到代码块，使用固定长度分块（避免破坏代码结构）",
            confidence=0.8,
            params={"chunkSize": 1500, "overlap": 200},
            features=features,
        )
    if features.totalLength > 2000:
        return ChunkDecision(
            strategy="sentence",
            reason=f"长文本（{features.totalLength} 字符），使用句子感知分块作为通用策略",
            confidence=0.65,
            params={"maxChars": 1200, "overlapChars": 150},
            features=features,
        )
    return ChunkDecision(
        strategy="fixed",
        reason="无明显特征，使用固定长度分块作为默认策略",
        confidence=0.5,
        params={"chunkSize": 1200, "overlap": 150},
        features=features,
    )


# ── 分块执行器 ───────────────────────────────────────────────────────────

def _fixed_chunk(text: str, params: dict) -> list[Chunk]:
    cleaned = _WHITESPACE.sub(" ", text).strip()
    chunk_size = params.get("chunkSize") or 1200
    overlap = params.get("overlap") or 150
    if not cleaned:
        return []
    chunks: list[Chunk] = []
    start, index = 0, 0
    while start < len(cleaned):
        end = min(start + chunk_size, len(cleaned))
        chunks.append(
            Chunk(text=cleaned[start:end], index=index, strategy="fixed",
                  startPos=start, endPos=end)
        )
        if end == len(cleaned):
            break
        start = max(0, end - overlap)
        index += 1
    return chunks


def _sentence_chunk(text: str, params: dict) -> list[Chunk]:
    cleaned = _WHITESPACE.sub(" ", text).strip()
    max_chars = params.get("maxChars") or 1000
    overlap_chars = params.get("overlapChars") or 120
    if not cleaned:
        return []
    parts = _extract_sentences(cleaned)
    chunks: list[Chunk] = []
    buf, start_pos, index = "", 0, 0
    for s in parts:
        if not buf:
            buf = s
            continue
        if len(buf) + 1 + len(s) <= max_chars:
            buf = f"{buf} {s}"
        else:
            chunks.append(Chunk(text=buf, index=index, strategy="sentence",
                                startPos=start_pos, endPos=start_pos + len(buf)))
            if overlap_chars > 0 and len(buf) > overlap_chars:
                tail = buf[len(buf) - overlap_chars:]
                start_pos = start_pos + len(buf) - len(tail)
                buf = f"{tail} {s}"
            else:
                start_pos = start_pos + len(buf)
                buf = s
            index += 1
    if buf:
        chunks.append(Chunk(text=buf, index=index, strategy="sentence",
                            startPos=start_pos, endPos=start_pos + len(buf)))
    return chunks


def _is_heading_line(line: str) -> bool:
    s = line.strip()
    if not s:
        return False
    if _HEADING_MD.match(s):
        return True
    if _HEADING_ZH.match(s):
        return True
    if _HEADING_NUM.match(s) and len(s) < 100:
        return True
    if _HEADING_ROMAN.match(s) and len(s) < 100:
        return True
    if _HEADING_CAPS.match(s) and len(s) < 80:
        return True
    return False


def _heading_chunk(text: str, params: dict) -> list[Chunk]:
    lines = re.sub(r"\r\n?", "\n", text).split("\n")
    max_chars = params.get("maxChars") or 1200
    overlap_chars = params.get("overlapChars") or 150

    sections: list[tuple[str, list[str]]] = []
    current_heading, current_content = "", []
    for ln in lines:
        if _is_heading_line(ln):
            if current_content:
                sections.append((current_heading, current_content))
            current_heading, current_content = ln.strip(), []
        else:
            current_content.append(ln)
    if current_content:
        sections.append((current_heading, current_content))

    chunks: list[Chunk] = []
    global_index, global_pos = 0, 0
    for section_idx, (heading, content) in enumerate(sections):
        section_text = _WHITESPACE.sub(" ", " ".join(content)).strip()
        if not section_text:
            continue
        for c in _sentence_chunk(section_text, {"maxChars": max_chars, "overlapChars": overlap_chars}):
            chunks.append(Chunk(
                text=c.text, index=global_index, strategy="heading",
                startPos=global_pos + c.startPos, endPos=global_pos + c.endPos,
                heading=heading, section=section_idx,
            ))
            global_index += 1
        global_pos += len(section_text)
    return chunks


def _score_chunks(chunks: list[Chunk]) -> list[Chunk]:
    for chunk in chunks:
        score = 0.5
        if 500 <= len(chunk.text) <= 2000:
            score += 0.2
        if re.search(r"[。！？!?]$", chunk.text.strip()):
            score += 0.15
        if chunk.heading:
            score += 0.1
        if not re.match(r"^[，、。！？!?,.]", chunk.text.strip()):
            score += 0.05
        chunk.semanticScore = min(1.0, score)
    return chunks


def smart_chunk(text: str) -> tuple[list[Chunk], ChunkDecision]:
    """入口：特征分析 → 自动决策 → 执行分块 → 语义评分。"""
    decision = auto_decide(analyze_text(text))
    if decision.strategy == "heading":
        chunks = _heading_chunk(text, decision.params)
    elif decision.strategy == "sentence":
        chunks = _sentence_chunk(text, decision.params)
    else:
        chunks = _fixed_chunk(text, decision.params)
    return _score_chunks(chunks), decision
