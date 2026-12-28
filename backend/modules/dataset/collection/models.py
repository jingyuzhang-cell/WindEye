"""数据集采集任务模型 — 与 data_collection/models.py 事件契约逐字段对齐.

差异点：
- 任务与所有事件多一个 ``domain`` 字段（数据域 key）
- "source" 在数据集语境下 = 子阶段名（关键词 / 投研数据来源名）

事件协议（camelCase 载荷）：
    task_start → (source_start → source_progress* → file_downloaded*
                  → source_complete)×N → task_complete | task_cancelled | task_error
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class CrawlFile:
    """一个成功下载或已存在的文件。"""

    source: str                 # 子阶段名（关键词 / 投研来源名）
    source_label: str
    file_name: str              # 磁盘上的安全文件名
    file_path: str              # 绝对路径
    size_bytes: int
    collected_at: str           # ISO-8601
    is_existing: bool = False   # True = 磁盘上已存在（跳过下载）


@dataclass
class SourceProgress:
    """单个子阶段执行期间的实时进度。"""

    source: str
    source_label: str
    status: str = "pending"     # "pending" | "running" | "completed" | "failed" | "cancelled"
    page: int = 0
    total_pages: int = 0
    scanned: int = 0            # 已扫描条目
    matched: int = 0            # 命中条目
    downloaded: int = 0         # 本次运行成功下载
    skipped: int = 0            # 已存在跳过
    failed: int = 0             # 失败次数
    message: str = ""


@dataclass
class ScrapeResult:
    """单个子阶段（一次 run_xxx_scraper 调用）的最终结果。"""

    source: str
    source_label: str
    status: str                 # "completed" | "failed" | "cancelled" | "timeout"
    files: list[CrawlFile] = field(default_factory=list)
    progress: SourceProgress | None = None
    error: str | None = None
    mode: str = ""              # "cninfo" | "sina_news" | "invest_corpus" | ...
    matched_files: int = 0
    existing_files_skipped: int = 0


@dataclass
class DatasetCrawlTask:
    """一次采集任务的内存态。"""

    task_id: str
    domain: str
    sources: list[str]          # 子阶段名列表
    status: str = "pending"     # "pending" | "running" | "completed" | "failed" | "cancelled"
    started_at: str = ""
    completed_at: str = ""
    results: dict[str, ScrapeResult] = field(default_factory=dict)
    event_log: list[dict] = field(default_factory=list)  # 断线重连回放缓冲（≤500）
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
        if len(self.event_log) > 500:
            self.event_log = self.event_log[-500:]


# ── SSE 事件工厂 ───────────────────────────────────────────────────────

def make_task_start_event(
    task_id: str, domain: str, sources: list[str], config: dict | None = None,
) -> dict:
    return {
        "event": "task_start",
        "data": {
            "taskId": task_id,
            "domain": domain,
            "sources": sources,
            "config": config or {},
            "startedAt": datetime.now(timezone.utc).isoformat(),
        },
    }


def make_source_start_event(
    task_id: str, domain: str, source: str, source_label: str,
) -> dict:
    return {
        "event": "source_start",
        "data": {
            "taskId": task_id,
            "domain": domain,
            "source": source,
            "sourceLabel": source_label,
        },
    }


def make_source_progress_event(
    task_id: str, domain: str, progress: SourceProgress,
) -> dict:
    return {
        "event": "source_progress",
        "data": {
            "taskId": task_id,
            "domain": domain,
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


def make_file_downloaded_event(
    task_id: str, domain: str, file: CrawlFile,
) -> dict:
    return {
        "event": "file_downloaded",
        "data": {
            "taskId": task_id,
            "domain": domain,
            "source": file.source,
            "sourceLabel": file.source_label,
            "fileName": file.file_name,
            "filePath": file.file_path,
            "sizeBytes": file.size_bytes,
            "collectedAt": file.collected_at,
            "isExisting": file.is_existing,
        },
    }


def make_source_complete_event(
    task_id: str, domain: str, result: ScrapeResult,
) -> dict:
    prog = result.progress
    return {
        "event": "source_complete",
        "data": {
            "taskId": task_id,
            "domain": domain,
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


def make_task_complete_event(
    task_id: str, domain: str, results: dict[str, ScrapeResult],
) -> dict:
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
            "domain": domain,
            "status": "failed" if all_failed and results else "completed",
            "totalFilesDownloaded": total_downloaded,
            "totalFilesSkipped": total_skipped,
            "totalFiles": total_files,
            "sourceResults": source_results,
        },
    }


def make_task_cancelled_event(task_id: str, domain: str) -> dict:
    return {
        "event": "task_cancelled",
        "data": {"taskId": task_id, "domain": domain},
    }


def make_task_error_event(task_id: str, domain: str, error: str) -> dict:
    return {
        "event": "task_error",
        "data": {"taskId": task_id, "domain": domain, "error": error},
    }
