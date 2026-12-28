# -*- coding: UTF-8 -*-
"""invest_corpus_crawler 服务化适配器.

投研投顾语料爬虫（用户提供整包，零改动拷入 ``invest_corpus/``）通过
import 方式接入：CLI 子进程在 Windows 下有 GBK 编码、CREATE_NO_WINDOW、
TerminateProcess 留下半行 JSONL 等问题，且无过程输出拿不到进度。

适配方式（不修改原包源码）：
- ``InstrumentedCorpusCrawler(CorpusCrawler)`` 覆写两个钩子：
  * ``_crawl_source`` — 复制原循环 + 取消检查点 + 每页进度回调
  * ``_save_raw_file`` — super() 原样落盘后发文件事件回调
  * ``run`` — 复制原实现，把 stats 挂到 self，取消/异常时保留部分统计
- ``run_invest_scraper(config)`` — load_config + 来源过滤 +
  override_source(max_pages/max_depth) + 输出目录重定向

输出布局（与原包一致）：
    {save_dir}/corpus.jsonl    抽取后的文本记录（断点续爬依据）
    {save_dir}/errors.jsonl    抓取错误日志
    {save_dir}/raw_files/      原始 PDF 等文件

progress_callback 载荷约定（与 cninfo/sina 对齐）：
- ``{"file": {"fileName", "filePath", "sizeBytes", "isExisting"}}``
- ``{"message", "page", "totalPages", "scanned", "downloaded",
   "skipped", "failed"}``
"""

from __future__ import annotations

import sys
import threading
import time
from collections import deque
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

_ADAPTER_DIR = Path(__file__).resolve().parent
_INVEST_SRC = _ADAPTER_DIR / "invest_corpus" / "src"
if str(_INVEST_SRC) not in sys.path:
    sys.path.insert(0, str(_INVEST_SRC))

from invest_corpus_crawler.config import (  # noqa: E402
    CrawlConfig,
    SourceConfig,
    load_config,
    override_source,
)
from invest_corpus_crawler.crawler import (  # noqa: E402
    CorpusCrawler,
    CrawlStats,
    is_allowed_url,
    normalize_url,
)
from invest_corpus_crawler.extractors import content_hash  # noqa: E402

CONFIG_PATH = _ADAPTER_DIR / "invest_corpus" / "configs" / "sources.json"

# 来源名 → 中文标签（子阶段展示与前端下拉用）
SOURCE_LABELS = {
    "sse_research_reports": "上交所研究报告",
    "szse_research_reports": "深交所研究报告",
    "csrc_investor_education": "证监会投资者教育",
    "sse_investor_education": "上交所投资者教育",
    "szse_investor_education": "深交所投资者教育",
}


class CrawlCancelledError(RuntimeError):
    """取消检查点触发时抛出。"""


class InstrumentedCorpusCrawler(CorpusCrawler):
    """带取消检查点与进度/文件回调的 CorpusCrawler。"""

    def __init__(
        self,
        config: CrawlConfig,
        output_dir: str | Path | None = None,
        *,
        cancel_event: Optional[threading.Event] = None,
        progress_callback: Optional[Callable] = None,
    ) -> None:
        super().__init__(config, output_dir=output_dir)
        self._cancel_event = cancel_event
        self._progress_callback = progress_callback
        self.last_stats = CrawlStats()
        self.current_source = ""

    # ── 回调辅助 ──────────────────────────────────────────────────

    def _notify(self, payload: dict) -> None:
        if self._progress_callback is None:
            return
        try:
            self._progress_callback(payload)
        except Exception:
            pass

    def _check_cancel(self) -> None:
        if self._cancel_event is not None and self._cancel_event.is_set():
            raise CrawlCancelledError()

    # ── 覆写钩子 ──────────────────────────────────────────────────

    def run(self, sources=None, dry_run: bool = False) -> CrawlStats:
        # 复制原实现：仅在循环前把 stats 挂到 self，
        # 使取消/异常时仍能取到部分统计。
        selected_sources = list(sources or self.config.sources)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self._load_seen_records()

        stats = CrawlStats()
        self.last_stats = stats
        for source in selected_sources:
            self.current_source = source.name
            self._crawl_source(source, stats, dry_run=dry_run)
        return stats

    def _crawl_source(self, source: SourceConfig, stats: CrawlStats, dry_run: bool) -> None:
        # 原 CorpusCrawler._crawl_source 的忠实复制，
        # 增加：循环顶取消检查点 + 每处理一个 URL 后的进度回调。
        self._check_cancel()

        queue: deque[tuple[str, int]] = deque((normalize_url(url), 0) for url in source.start_urls)
        queued = {url for url, _ in queue}
        fetched_for_source = 0

        while queue and fetched_for_source < source.max_pages:
            self._check_cancel()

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

            # 进度回调（每个 URL 处理完毕后）。
            s = stats.by_source.get(source.name, {})
            self._notify({
                "message": (
                    f"{source.name}: 已抓取 {fetched_for_source}/{source.max_pages} 页，"
                    f"入库 {s.get('saved', 0)}，跳过 {s.get('skipped', 0)}，"
                    f"失败 {s.get('errors', 0)}"
                ),
                "page": fetched_for_source,
                "totalPages": source.max_pages,
                "scanned": fetched_for_source,
                "downloaded": s.get("saved", 0),
                "skipped": s.get("skipped", 0),
                "failed": s.get("errors", 0),
            })

            time.sleep(max(0.0, source.delay_seconds))

    def _save_raw_file(self, source_name: str, url: str, body: bytes, suffix: str) -> Path:
        # super() 原样落盘（含存在跳过逻辑），之后发文件事件回调。
        digest = content_hash(url)[:16]
        path = self.raw_dir / f"{source_name}-{digest}{suffix}"
        existed = path.exists() and path.stat().st_size > 0

        saved_path = super()._save_raw_file(source_name, url, body, suffix)

        try:
            size = saved_path.stat().st_size
        except OSError:
            size = 0

        self._notify({
            "file": {
                "fileName": saved_path.name,
                "filePath": str(saved_path.resolve()),
                "sizeBytes": size,
                "isExisting": existed,
            }
        })
        return saved_path


def list_invest_sources() -> List[Dict[str, object]]:
    """列出配置文件中可用的投研数据来源（供前端下拉）。"""
    config = load_config(CONFIG_PATH)
    return [
        {
            "name": s.name,
            "label": SOURCE_LABELS.get(s.name, s.name),
            "allowedDomains": s.allowed_domains,
            "maxPages": s.max_pages,
            "maxDepth": s.max_depth,
        }
        for s in config.sources
    ]


def run_invest_scraper(config: dict) -> dict:
    """服务化入口：按 config 执行投研投顾语料采集。

    config 键：
        sources: list[str]      要爬取的来源名（缺省 = 全部）
        save_dir: str|Path      输出目录（corpus.jsonl / errors.jsonl / raw_files/）
        max_pages: int|None     覆盖各来源最大页数
        max_depth: int|None     覆盖各来源最大深度
        _cancel_event / progress_callback  同 cninfo/sina

    返回键与 cninfo/sina 对齐；额外含 stats_by_source / corpus_jsonl。
    """
    save_dir = Path(config.get("save_dir") or (Path.cwd() / "invest_corpus_data"))
    save_dir.mkdir(parents=True, exist_ok=True)

    selected_names = config.get("sources") or None
    max_pages_override = config.get("max_pages")
    max_depth_override = config.get("max_depth")
    cancel_event = config.get("_cancel_event")
    progress_callback = config.get("progress_callback")

    base = load_config(CONFIG_PATH)
    base = replace(base, output_dir=str(save_dir))

    sources = list(base.sources)
    if selected_names:
        wanted = set(selected_names)
        sources = [s for s in sources if s.name in wanted]
        missing = wanted - {s.name for s in sources}
        if missing:
            raise ValueError(f"未知的投研数据来源: {', '.join(sorted(missing))}")

    sources = [
        override_source(
            s,
            max_pages=int(max_pages_override) if max_pages_override else None,
            max_depth=int(max_depth_override) if max_depth_override else None,
        )
        for s in sources
    ]
    crawl_config = replace(base, sources=sources)

    files: List[Dict] = []
    existing_skipped = 0

    def _wrapped_callback(payload: dict) -> None:
        nonlocal existing_skipped
        f = payload.get("file")
        if f:
            if f.get("isExisting"):
                existing_skipped += 1
            files.append({
                "fileName": f.get("fileName", ""),
                "filePath": f.get("filePath", ""),
                "sizeBytes": int(f.get("sizeBytes", 0) or 0),
                "collectedAt": datetime.now(timezone.utc).isoformat(),
            })
        if progress_callback is not None:
            try:
                progress_callback(payload)
            except Exception:
                pass

    crawler = InstrumentedCorpusCrawler(
        crawl_config,
        output_dir=save_dir,
        cancel_event=cancel_event,
        progress_callback=_wrapped_callback,
    )

    cancelled = False
    error: Optional[str] = None

    try:
        stats = crawler.run()
    except CrawlCancelledError:
        cancelled = True
        stats = crawler.last_stats
    except Exception as exc:
        error = str(exc)
        stats = crawler.last_stats

    by_source = stats.by_source or {}
    saved_records = int(stats.saved or 0)
    errors = int(stats.errors or 0)

    # 统计中 saved 是 corpus.jsonl 记录数；文件数以 raw_files 事件为准。
    downloaded = len([f for f in files])
    files_downloaded = downloaded - existing_skipped if downloaded >= existing_skipped else 0

    return {
        "files_downloaded": files_downloaded,
        "matched_files": saved_records,
        "existing_files_skipped": existing_skipped,
        "failed": errors,
        "cancelled": cancelled,
        "error": error,
        "save_dir": str(save_dir.resolve()),
        "index_csv": str((save_dir / "corpus.jsonl").resolve()),
        "files": files,
        "mode": "invest_corpus",
        "stats_by_source": by_source,
        "corpus_jsonl": str((save_dir / "corpus.jsonl").resolve()),
    }
