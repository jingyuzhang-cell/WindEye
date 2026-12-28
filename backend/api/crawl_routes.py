"""Risk Event Crawl API — new task-oriented endpoints with per-source progress.

Replaces the old POST /api/v1/pipeline/crawl/run SSE endpoint with a
taskId-based design that supports:

- Concurrent execution across SSE/SZSE/BSE exchanges
- SSE reconnection via GET .../events (replay cached events if complete)
- Independent per-source cancellation and progress
- Standardized event protocol (task_start → source_start → source_progress
  → file_downloaded → source_complete → task_complete)
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from data_collection.crawl_service import RiskEventCrawlService, SOURCE_LABELS
from data_collection.models import (
    CrawlTask,
    make_task_error_event,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/crawl", tags=["crawl"])

# ── Shared service instance ───────────────────────────────────────────

_crawl_service = RiskEventCrawlService()

# In-memory store of active SSE event queues and cancel events, keyed by
# task_id.  This allows the events endpoint to attach to a running task.
_active_streams: dict[str, dict] = {}  # task_id → {queue, cancel_event, async_task}


# ── Request / Response schemas ────────────────────────────────────────


class RiskEventCrawlRequest(BaseModel):
    sources: list[str] = Field(
        default=["sse", "szse", "bse"],
        description="Exchange sources to crawl: sse, szse, bse, csrc",
    )
    date_start: str | None = Field(default=None, description="Start date YYYY-MM-DD")
    date_end: str | None = Field(default=None, description="End date YYYY-MM-DD")
    keywords: list[str] = Field(default_factory=list)
    max_pages: int = Field(default=5, ge=1, le=50)
    max_files: int = Field(default=0, ge=0, le=500, description="Max files per source (0 = unlimited)")
    headless: bool = Field(default=True, description="Run browser in headless mode")


class CrawlRunResponse(BaseModel):
    taskId: str
    sources: list[str]
    startedAt: str


# ── Helpers ───────────────────────────────────────────────────────────


def _validate_sources(sources: list[str]) -> None:
    valid = {"sse", "szse", "bse", "csrc"}
    for s in sources:
        if s not in valid:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown source '{s}'. Valid: {sorted(valid)}",
            )


def _task_status(task: CrawlTask) -> dict:
    """Build a JSON-safe status summary for a task."""
    return {
        "taskId": task.task_id,
        "status": task.status,
        "sources": task.sources,
        "startedAt": task.started_at,
        "completedAt": task.completed_at,
        "results": {
            src: {
                "source": r.source,
                "sourceLabel": r.source_label,
                "status": r.status,
                "mode": r.mode,
                "error": r.error,
                "downloaded": r.progress.downloaded if r.progress else 0,
                "matched": r.matched_files,
                "skipped": r.existing_files_skipped,
                "fileCount": len(r.files),
            }
            for src, r in task.results.items()
        },
    }


# ── Endpoints ─────────────────────────────────────────────────────────


@router.post("/risk-events/run")
async def run_risk_event_crawl(payload: RiskEventCrawlRequest, request: Request):
    """Start a risk-event crawl task across the requested exchanges.

    Returns immediately with a taskId.  The client should then connect to
    ``GET /api/v1/crawl/risk-events/{taskId}/events`` for real-time SSE
    progress, or poll ``GET /api/v1/crawl/risk-events/{taskId}``.
    """
    _validate_sources(payload.sources)

    config = {
        "max_pages": payload.max_pages,
        "max_files": payload.max_files,
        "date_start": payload.date_start or "",
        "date_end": payload.date_end or "",
        "keywords": payload.keywords or [],
        "headless": payload.headless,
    }

    task = _crawl_service.create_task(payload.sources, config)

    return CrawlRunResponse(
        taskId=task.task_id,
        sources=task.sources,
        startedAt=datetime.now(timezone.utc).isoformat(),
    )


@router.get("/risk-events/{task_id}/events")
async def stream_risk_event_crawl(task_id: str, request: Request):
    """SSE stream for real-time crawl progress (supports reconnection).

    - If the task is *running*, events are streamed live from the
      in-memory event queue.
    - If the task is *completed* (or failed/cancelled), cached events
      are replayed immediately and the stream closes.
    - If the task is *pending* (run endpoint called but execution not
      yet started), the stream waits for events or times out.
    """
    task = _crawl_service.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")

    async def event_generator():
        # If task already finished, replay cached events
        if task.status in {"completed", "failed", "cancelled"}:
            yield ": connected\n\n"
            for event in task.event_log:
                event_name = event.get("event", "message")
                event_data = json.dumps(event.get("data", {}), ensure_ascii=False)
                yield f"event: {event_name}\ndata: {event_data}\n\n"
            return

        # Task is running or pending — connect to the live queue
        stream_entry = _active_streams.get(task_id)
        if stream_entry is None:
            # Task was created via run but execution hasn't been picked up yet.
            # The caller must first call POST /run with _execute=true, or the
            # old orchestrator-style flow kicked in.  Return current status.
            yield f"event: task_start\ndata: {json.dumps({'taskId': task_id, 'status': task.status}, ensure_ascii=False)}\n\n"
            return

        event_queue: asyncio.Queue = stream_entry["queue"]
        yield ": connected\n\n"

        while True:
            try:
                event = await asyncio.wait_for(event_queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                # Check if client disconnected
                if await request.is_disconnected():
                    return
                yield ": heartbeat\n\n"
                continue

            event_name = event.get("event", "message")
            event_data = json.dumps(event.get("data", {}), ensure_ascii=False)

            # Save to replay buffer
            task.push_event(event)

            yield f"event: {event_name}\ndata: {event_data}\n\n"

            # Terminal events close the stream
            if event_name in {"task_complete", "task_error", "task_cancelled"}:
                return

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
            "Access-Control-Allow-Origin": "*",
        },
    )


@router.post("/risk-events/{task_id}/execute")
async def execute_risk_event_crawl(task_id: str, request: Request):
    """Execute a previously-created crawl task (two-phase: create → execute).

    This endpoint starts the actual scraper execution and returns immediately.
    The client receives progress via the SSE events endpoint.
    """
    task = _crawl_service.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")
    if task.status == "running":
        raise HTTPException(status_code=400, detail="Task is already running")

    event_queue: asyncio.Queue = asyncio.Queue()
    cancel_event = asyncio.Event()

    async def _execute():
        try:
            await _crawl_service.run(task, event_queue, cancel_event)
        except Exception as exc:
            logger.exception("Crawl task %s failed", task_id)
            event_queue.put_nowait(
                make_task_error_event(task_id, str(exc))
            )
        finally:
            _active_streams.pop(task_id, None)

    async_task = asyncio.create_task(_execute())
    _active_streams[task_id] = {
        "queue": event_queue,
        "cancel_event": cancel_event,
        "async_task": async_task,
    }

    return {
        "taskId": task_id,
        "status": "executing",
        "message": "Task execution started. Connect to GET /risk-events/{taskId}/events for progress.",
    }


@router.get("/risk-events/{task_id}")
async def get_task_status(task_id: str):
    """Get current status and results for a crawl task."""
    task = _crawl_service.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")
    return _task_status(task)


@router.post("/risk-events/{task_id}/cancel")
async def cancel_task(task_id: str):
    """Cancel a running crawl task."""
    task = _crawl_service.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")
    if task.status != "running":
        raise HTTPException(status_code=400, detail=f"Task is not running (status: {task.status})")

    stream_entry = _active_streams.get(task_id)
    if stream_entry:
        stream_entry["cancel_event"].set()

    return {"taskId": task_id, "status": "cancelling"}


@router.get("/risk-events/{task_id}/files")
async def get_task_files(task_id: str, source: str | None = Query(default=None)):
    """Get downloaded files for a crawl task, optionally filtered by source."""
    task = _crawl_service.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"Task not found: {task_id}")

    files = []
    for src, result in task.results.items():
        if source and src != source:
            continue
        for f in result.files:
            files.append({
                "source": f.source,
                "sourceLabel": f.source_label,
                "fileName": f.file_name,
                "filePath": f.file_path,
                "sizeBytes": f.size_bytes,
                "collectedAt": f.collected_at,
                "isExisting": f.is_existing,
            })

    return {"taskId": task_id, "files": files, "total": len(files)}


@router.get("/tasks")
async def list_tasks(limit: int = Query(default=20, ge=1, le=100)):
    """List recent crawl tasks."""
    return {"tasks": _crawl_service.list_tasks(limit)}


# ── Combined run+execute convenience endpoint ────────────────────────


@router.post("/risk-events/run-and-execute")
async def run_and_execute(payload: RiskEventCrawlRequest, request: Request):
    """Create AND execute a crawl task in one call (convenience).

    Returns taskId — connect to GET /risk-events/{taskId}/events for progress.
    """
    _validate_sources(payload.sources)

    config = {
        "max_pages": payload.max_pages,
        "max_files": payload.max_files,
        "date_start": payload.date_start or "",
        "date_end": payload.date_end or "",
        "keywords": payload.keywords or [],
        "headless": payload.headless,
    }

    task = _crawl_service.create_task(payload.sources, config)

    event_queue: asyncio.Queue = asyncio.Queue()
    cancel_event = asyncio.Event()

    async def _execute():
        try:
            await _crawl_service.run(task, event_queue, cancel_event)
        except Exception as exc:
            logger.exception("Crawl task %s failed", task.task_id)
            event_queue.put_nowait(
                make_task_error_event(task.task_id, str(exc))
            )
        finally:
            _active_streams.pop(task.task_id, None)

    async_task = asyncio.create_task(_execute())
    _active_streams[task.task_id] = {
        "queue": event_queue,
        "cancel_event": cancel_event,
        "async_task": async_task,
    }

    return CrawlRunResponse(
        taskId=task.task_id,
        sources=task.sources,
        startedAt=task.started_at,
    )
