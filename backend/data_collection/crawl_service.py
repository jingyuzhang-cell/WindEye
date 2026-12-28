"""Risk Event Crawl Service — unified service layer between API and scrapers.

Manages crawl task lifecycle, coordinates parallel scraper execution across
the three exchanges (SSE/SZSE/BSE), and bridges synchronous scrapers to the
async SSE event stream.

Scrapers are kept pure: they know nothing about SSE, frontend, Neo4j, or Dify.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .models import (
    CrawlFile,
    CrawlTask,
    ScrapeResult,
    SourceProgress,
    make_file_downloaded_event,
    make_source_complete_event,
    make_source_progress_event,
    make_source_start_event,
    make_task_cancelled_event,
    make_task_complete_event,
    make_task_error_event,
    make_task_start_event,
)

logger = logging.getLogger(__name__)

DATA_DIR = os.path.join(os.path.dirname(__file__), "scrapers", "data")
SOURCE_LABELS = {"sse": "上交所", "szse": "深交所", "bse": "北交所", "csrc": "证监会"}

_PER_SOURCE_TIMEOUT = int(os.getenv("CRAWL_SOURCE_TIMEOUT_SECONDS", "180"))


def _scrape_source(
    source: str,
    config: dict,
    cancel_event: threading.Event | None,
    progress_queue: asyncio.Queue | None,
    loop,
) -> ScrapeResult:
    """Run a single scraper in a thread, bridging to the async event queue.

    Called via asyncio.to_thread().  progress_queue and loop are used to
    emit file_downloaded events into the SSE stream without the scraper
    knowing about SSE.
    """
    source_label = SOURCE_LABELS.get(source, source.upper())

    from .scrapers.risk_event_scraper import (
        _result as legacy_result,
        _pdf_files,
        run_risk_event_scraper,
    )
    from .scrapers.utils import is_valid_pdf

    save_dir = os.path.join(DATA_DIR, "risk_events", source)

    def _progress_callback(payload: dict) -> None:
        """Bridge: sync callback → async SSE event queue."""
        if progress_queue is None or loop is None:
            return
        try:
            file_info = payload.get("file") or {}
            file_name = file_info.get("fileName", "")
            file_path = file_info.get("filePath", "")
            size_bytes = int(file_info.get("sizeBytes", 0) or 0)
            loop.call_soon_threadsafe(
                progress_queue.put_nowait,
                make_file_downloaded_event(
                    task_id="",  # filled by the async side
                    file=CrawlFile(
                        source=source,
                        source_label=source_label,
                        file_name=file_name,
                        file_path=file_path,
                        size_bytes=size_bytes,
                        collected_at=datetime.now(timezone.utc).isoformat(),
                    ),
                ),
            )
        except Exception:
            logger.debug("Progress callback bridge failed", exc_info=True)

    try:
        run_config = dict(config)
        run_config["source"] = source
        run_config["progress_callback"] = _progress_callback
        # Thread the cancel_event through to where scraper loops check it
        run_config["_cancel_event"] = cancel_event

        legacy_dict = run_risk_event_scraper(run_config)

        # Build standardized result from legacy dict
        downloaded = int(legacy_dict.get("files_downloaded", 0) or 0)
        matched = int(legacy_dict.get("matched_files", 0) or 0)
        existing = int(legacy_dict.get("existing_files_skipped", 0) or 0)
        error = legacy_dict.get("error")

        # Build CrawlFile list from saved directory
        files: list[CrawlFile] = []
        for f in legacy_dict.get("files", []) or []:
            files.append(CrawlFile(
                source=source,
                source_label=source_label,
                file_name=f.get("fileName", ""),
                file_path=f.get("filePath", ""),
                size_bytes=int(f.get("sizeBytes", 0) or 0),
                collected_at=f.get("collectedAt", datetime.now(timezone.utc).isoformat()),
                is_existing=False,
            ))

        # Also scan for existing files that were skipped
        scanned_dir = legacy_dict.get("save_dir", save_dir)
        if os.path.isdir(scanned_dir):
            from .scrapers.utils import is_valid_pdf
            seen_names = {f.file_name for f in files}
            for name in sorted(os.listdir(scanned_dir)):
                if name in seen_names:
                    continue
                fpath = os.path.join(scanned_dir, name)
                if not is_valid_pdf(fpath):
                    continue
                files.append(CrawlFile(
                    source=source,
                    source_label=source_label,
                    file_name=name,
                    file_path=os.path.abspath(fpath),
                    size_bytes=os.path.getsize(fpath),
                    collected_at=datetime.fromtimestamp(
                        os.path.getmtime(fpath), tz=timezone.utc
                    ).isoformat(),
                    is_existing=True,
                ))

        progress = SourceProgress(
            source=source,
            source_label=source_label,
            status="failed" if error else "completed",
            matched=matched,
            downloaded=downloaded,
            skipped=existing,
            message=error or f"完成: 下载 {downloaded}, 匹配 {matched}, 已存在 {existing}",
        )

        return ScrapeResult(
            source=source,
            source_label=source_label,
            status="failed" if error else "completed",
            files=files,
            progress=progress,
            error=error,
            mode=legacy_dict.get("mode", ""),
            matched_files=matched,
            existing_files_skipped=existing,
        )

    except Exception as exc:
        logger.exception("Scraper %s failed", source)
        return ScrapeResult(
            source=source,
            source_label=source_label,
            status="failed",
            error=str(exc),
            mode="error",
        )


class RiskEventCrawlService:
    """Manages crawl task lifecycle with concurrent exchange execution."""

    def __init__(self):
        self._tasks: dict[str, CrawlTask] = {}

    # ── task management ──────────────────────────────────────────────

    def create_task(self, sources: list[str], config: dict) -> CrawlTask:
        task_id = f"crawl_{uuid.uuid4().hex[:12]}"
        task = CrawlTask(
            task_id=task_id,
            sources=sources,
            config=config,
        )
        self._tasks[task_id] = task
        # Prune old tasks (keep last 200)
        if len(self._tasks) > 200:
            oldest = sorted(
                self._tasks.keys(),
                key=lambda tid: self._tasks[tid].started_at or "",
            )
            for tid in oldest[:50]:
                del self._tasks[tid]
        return task

    def get_task(self, task_id: str) -> CrawlTask | None:
        return self._tasks.get(task_id)

    def list_tasks(self, limit: int = 20) -> list[dict]:
        tasks = sorted(
            self._tasks.values(),
            key=lambda t: t.started_at or t.completed_at or "",
            reverse=True,
        )
        return [
            {
                "taskId": t.task_id,
                "sources": t.sources,
                "status": t.status,
                "startedAt": t.started_at,
                "completedAt": t.completed_at,
                "sourceCount": len(t.results),
                "totalFiles": sum(len(r.files) for r in t.results.values()),
            }
            for t in tasks[:limit]
        ]

    # ── execution ────────────────────────────────────────────────────

    async def run(
        self,
        task: CrawlTask,
        event_queue: asyncio.Queue,
        cancel_event: asyncio.Event,
    ) -> dict[str, ScrapeResult]:
        """Execute all sources concurrently, pushing SSE events to queue.

        Returns a dict of source → ScrapeResult.
        """
        task.mark_running()
        loop = asyncio.get_running_loop()

        def _is_cancelled() -> bool:
            return cancel_event.is_set()

        event_queue.put_nowait(
            make_task_start_event(task.task_id, task.sources, task.config)
        )

        if _is_cancelled():
            task.mark_cancelled()
            event_queue.put_nowait(make_task_cancelled_event(task.task_id))
            return {}

        # Build per-source configs
        cfg = task.config or {}
        max_pages = int(cfg.get("max_pages", 5) or 1)
        max_files = int(cfg.get("max_files", 0) or 0)
        date_start = cfg.get("date_start", "")
        date_end = cfg.get("date_end", "")
        keywords = cfg.get("keywords") or []
        headless = bool(cfg.get("headless", True))

        base_config = {
            "max_pages": max_pages,
            "max_files": max_files,
            "date_start": date_start,
            "date_end": date_end,
            "keywords": keywords,
            "headless": headless,
        }

        # Per-source thread cancellation events
        thread_cancel_events: dict[str, threading.Event] = {
            source: threading.Event() for source in task.sources
        }

        # Emit source_start for each source
        for source in task.sources:
            if _is_cancelled():
                break
            label = SOURCE_LABELS.get(source, source.upper())
            event_queue.put_nowait(
                make_source_start_event(task.task_id, source, label)
            )

        async def _run_one_source(source: str) -> ScrapeResult:
            """Run one scraper in thread pool with timeout."""
            if _is_cancelled():
                return ScrapeResult(
                    source=source,
                    source_label=SOURCE_LABELS.get(source, source.upper()),
                    status="cancelled",
                )

            label = SOURCE_LABELS.get(source, source.upper())
            t_event = thread_cancel_events.get(source)

            # Push initial progress
            event_queue.put_nowait(
                make_source_progress_event(
                    task.task_id,
                    SourceProgress(
                        source=source,
                        source_label=label,
                        status="running",
                        total_pages=max_pages,
                        message="启动中...",
                    ),
                )
            )

            source_config = dict(base_config)
            source_config["source"] = source

            timeout = max(_PER_SOURCE_TIMEOUT, max_pages * 20)
            try:
                result = await asyncio.wait_for(
                    asyncio.to_thread(
                        _scrape_source,
                        source,
                        source_config,
                        t_event,
                        event_queue,
                        loop,
                    ),
                    timeout=timeout,
                )
            except asyncio.TimeoutError:
                t_event.set()
                result = ScrapeResult(
                    source=source,
                    source_label=label,
                    status="failed",
                    error=f"超时 ({timeout}秒)",
                )
            except asyncio.CancelledError:
                t_event.set()
                result = ScrapeResult(
                    source=source,
                    source_label=label,
                    status="cancelled",
                )

            # Store result
            task.results[source] = result

            # Push source_complete
            event_queue.put_nowait(
                make_source_complete_event(task.task_id, result)
            )

            return result

        # ── Concurrent execution ──
        if _is_cancelled():
            task.mark_cancelled()
            event_queue.put_nowait(make_task_cancelled_event(task.task_id))
            return {}

        coros = [_run_one_source(s) for s in task.sources]
        results_list = await asyncio.gather(*coros, return_exceptions=True)

        # Collect results (handle exceptions from gather)
        for i, r in enumerate(results_list):
            source = task.sources[i]
            if isinstance(r, Exception):
                task.results[source] = ScrapeResult(
                    source=source,
                    source_label=SOURCE_LABELS.get(source, source.upper()),
                    status="failed",
                    error=str(r),
                )

        # ── Finalize ──
        all_failed = all(
            r.status == "failed" for r in task.results.values()
        ) if task.results else True

        if _is_cancelled():
            task.mark_cancelled()
            event_queue.put_nowait(make_task_cancelled_event(task.task_id))
        elif all_failed:
            task.mark_failed()
            event_queue.put_nowait(
                make_task_error_event(
                    task.task_id,
                    "所有数据源采集失败",
                )
            )
        else:
            task.mark_completed()
            event_queue.put_nowait(
                make_task_complete_event(task.task_id, task.results)
            )

        return task.results

    async def cancel(self, task_id: str, cancel_event: asyncio.Event) -> bool:
        """Signal cancellation for a running task."""
        task = self._tasks.get(task_id)
        if task is None:
            return False
        if task.status != "running":
            return False
        cancel_event.set()
        return True
