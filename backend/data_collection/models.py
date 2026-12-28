"""Unified data models for risk event crawl results.

These models serve as the contract between scrapers, service layer, and API —
scraper details (JSONP/CDP/Selenium) never leak to frontend or Pipeline through
these standardized structures.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class CrawlFile:
    """A single successfully downloaded or existing PDF file."""

    source: str                 # "sse" | "szse" | "bse"
    source_label: str           # "上交所" | "深交所" | "北交所"
    file_name: str              # safe file name on disk
    file_path: str              # absolute path
    size_bytes: int
    collected_at: str           # ISO-8601 datetime
    is_existing: bool = False   # True when file was already on disk (skipped)


@dataclass
class SourceProgress:
    """Real-time progress of one exchange source during crawl."""

    source: str
    source_label: str
    status: str = "pending"     # "pending" | "running" | "completed" | "failed" | "cancelled"
    page: int = 0
    total_pages: int = 0
    scanned: int = 0            # rows / entries examined
    matched: int = 0            # entries matching risk keywords
    downloaded: int = 0         # files successfully downloaded this run
    skipped: int = 0            # files already existed on disk
    failed: int = 0            # download attempts that failed
    message: str = ""


@dataclass
class ScrapeResult:
    """Final result from one exchange scraper invocation."""

    source: str                 # "sse" | "szse" | "bse"
    source_label: str           # "上交所" | "深交所" | "北交所"
    status: str                 # "completed" | "failed" | "cancelled"
    files: list[CrawlFile] = field(default_factory=list)
    progress: SourceProgress | None = None
    error: str | None = None
    mode: str = ""              # "api" | "browser" | "hybrid" | "cdp_browser" | "browser_table"
    matched_files: int = 0
    existing_files_skipped: int = 0


@dataclass
class CrawlTask:
    """In-memory state for one crawl task."""

    task_id: str
    sources: list[str]
    status: str = "pending"     # "pending" | "running" | "completed" | "failed" | "cancelled"
    started_at: str = ""
    completed_at: str = ""
    results: dict[str, ScrapeResult] = field(default_factory=dict)
    event_log: list[dict] = field(default_factory=list)  # replay buffer for reconnect
    config: dict | None = None

    def mark_running(self) -> None:
        self.status = "running"
        self.started_at = datetime.now(timezone.utc).isoformat()

    def mark_completed(self) -> None:
        self.status = "completed"
        self.completed_at = datetime.now(timezone.utc).isoformat()

    def mark_failed(self) -> None:
        self.status = "failed"
        self.completed_at = datetime.now(timezone.utc).isoformat()

    def mark_cancelled(self) -> None:
        self.status = "cancelled"
        self.completed_at = datetime.now(timezone.utc).isoformat()

    def push_event(self, event: dict) -> None:
        self.event_log.append(event)
        # Keep at most 500 events for replay
        if len(self.event_log) > 500:
            self.event_log = self.event_log[-500:]


# ── SSE event factory helpers ──────────────────────────────────────────

def make_task_start_event(task_id: str, sources: list[str], config: dict | None = None) -> dict:
    return {
        "event": "task_start",
        "data": {
            "taskId": task_id,
            "sources": sources,
            "config": config or {},
            "startedAt": datetime.now(timezone.utc).isoformat(),
        },
    }


def make_source_start_event(task_id: str, source: str, source_label: str) -> dict:
    return {
        "event": "source_start",
        "data": {
            "taskId": task_id,
            "source": source,
            "sourceLabel": source_label,
        },
    }


def make_source_progress_event(task_id: str, progress: SourceProgress) -> dict:
    return {
        "event": "source_progress",
        "data": {
            "taskId": task_id,
            "source": progress.source,
            "sourceLabel": progress.source_label,
            "status": progress.status,
            "page": progress.page,
            "totalPages": progress.total_pages,
            "scanned": progress.scanned,
            "matched": progress.matched,
            "downloaded": progress.downloaded,
            "skipped": progress.skipped,
            "failed": progress.failed,
            "message": progress.message,
        },
    }


def make_file_downloaded_event(task_id: str, file: CrawlFile) -> dict:
    return {
        "event": "file_downloaded",
        "data": {
            "taskId": task_id,
            "source": file.source,
            "sourceLabel": file.source_label,
            "fileName": file.file_name,
            "filePath": file.file_path,
            "sizeBytes": file.size_bytes,
            "collectedAt": file.collected_at,
            "isExisting": file.is_existing,
        },
    }


def make_source_complete_event(task_id: str, result: ScrapeResult) -> dict:
    prog = result.progress
    return {
        "event": "source_complete",
        "data": {
            "taskId": task_id,
            "source": result.source,
            "sourceLabel": result.source_label,
            "status": result.status,
            "mode": result.mode,
            "matchedFiles": result.matched_files,
            "existingFilesSkipped": result.existing_files_skipped,
            "downloaded": prog.downloaded if prog else 0,
            "scanned": prog.scanned if prog else 0,
            "error": result.error,
            "fileCount": len(result.files),
        },
    }


def make_task_complete_event(task_id: str, results: dict[str, ScrapeResult]) -> dict:
    total_downloaded = sum(
        r.progress.downloaded if r.progress else 0 for r in results.values()
    )
    total_skipped = sum(
        r.progress.skipped if r.progress else 0 for r in results.values()
    )
    total_files = sum(len(r.files) for r in results.values())
    all_failed = all(r.status == "failed" for r in results.values())

    source_results = []
    for r in results.values():
        prog = r.progress
        source_results.append({
            "source": r.source,
            "sourceLabel": r.source_label,
            "status": r.status,
            "mode": r.mode,
            "filesDownloaded": prog.downloaded if prog else 0,
            "filesSkipped": prog.skipped if prog else 0,
            "matchedFiles": r.matched_files,
            "error": r.error,
        })

    return {
        "event": "task_complete",
        "data": {
            "taskId": task_id,
            "status": "failed" if all_failed and results else "completed",
            "totalFilesDownloaded": total_downloaded,
            "totalFilesSkipped": total_skipped,
            "totalFiles": total_files,
            "sourceResults": source_results,
        },
    }


def make_task_cancelled_event(task_id: str) -> dict:
    return {
        "event": "task_cancelled",
        "data": {"taskId": task_id},
    }


def make_task_error_event(task_id: str, error: str) -> dict:
    return {
        "event": "task_error",
        "data": {"taskId": task_id, "error": error},
    }
