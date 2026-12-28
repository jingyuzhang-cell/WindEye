"""Dataset collection API — 多领域数据采集（/dataset/collection 页面后端）.

四个数据域（新闻舆情 / 风险事件 / 投研投顾 / 法律法规）统一前缀
``/api/v1/dataset``，提供：

- 域元数据与文件统计（GET /domains）
- 爬虫采集任务（run-and-execute + SSE events + status + cancel）
- 手动导入上传（POST /{domain}/uploads，追加语义）
- 源文件管理（GET/DELETE /{domain}/files）

SSE 事件协议与 /api/v1/crawl 一致（task_start → source_start →
source_progress → file_downloaded → source_complete → task_complete...），
载荷多一个 domain 字段。
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from datetime import datetime, timezone

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from modules.dataset.collection.domains import (
    DATASET_ROOT,
    DOMAINS,
    domain_overview,
    validate_domain,
)
from modules.dataset.collection.models import DatasetCrawlTask, make_task_error_event
from modules.dataset.collection.scrapers.invest_corpus_adapter import list_invest_sources
from modules.dataset.collection.scrapers.risk_event_exchange_adapter import (
    list_risk_event_sources,
)
from modules.dataset.collection.services.dataset_crawl_service import (
    DatasetCrawlService,
    DomainBusyError,
    build_stages,
)
from modules.dataset.collection.services.file_store import (
    clear_domain,
    delete_domain_file,
    save_uploads,
    scan_domain_files,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/dataset", tags=["dataset"])

# ── 共享服务实例 ───────────────────────────────────────────────────────

_dataset_service = DatasetCrawlService()

# 活动任务的 SSE 事件队列与取消信号（task_id → entry），
# 供 events 端点挂接到运行中的任务。
_active_streams: dict[str, dict] = {}


# ── 请求 / 响应模型 ────────────────────────────────────────────────────

class DatasetCrawlRequest(BaseModel):
    keywords: list[str] = Field(default_factory=list, description="检索关键词（新闻/风险事件域）")
    date_start: str | None = Field(default=None, description="开始日期 YYYY-MM-DD")
    date_end: str | None = Field(default=None, description="结束日期 YYYY-MM-DD")
    company_keywords: list[str] = Field(
        default_factory=list, description="公司二次过滤（仅新闻域；空 = 不限公司）"
    )
    company_match_scope: str = Field(default="title_body", description="title | title_body")
    max_pages: int = Field(default=1, ge=1, le=200, description="每关键词/每来源最大页数")
    max_depth: int | None = Field(default=None, ge=1, le=5, description="投研爬取深度覆盖")
    sources: list[str] = Field(default_factory=list, description="投研/风险事件数据来源名（空 = 全部）")
    headless: bool = Field(default=True, description="风险事件浏览器无头模式（Edge/Chrome）")


class DatasetCrawlRunResponse(BaseModel):
    taskId: str
    domain: str
    sources: list[str]
    startedAt: str


# ── 辅助 ───────────────────────────────────────────────────────────────

def _validate_date(value: str | None, field_name: str) -> str:
    if not value:
        return ""
    try:
        datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(
            status_code=400, detail=f"{field_name} 格式错误，应为 YYYY-MM-DD: {value}"
        ) from None
    return value


def _build_task_config(domain: str, payload: DatasetCrawlRequest) -> dict:
    """把请求体转成服务/爬虫可用的任务 config。"""
    config: dict = {
        "keywords": [k for k in payload.keywords if k.strip()],
        "date_start": _validate_date(payload.date_start, "date_start"),
        "date_end": _validate_date(payload.date_end, "date_end"),
        "max_pages": payload.max_pages,
    }
    if domain == "news_sentiment":
        config["company_keywords"] = [k for k in payload.company_keywords if k.strip()]
        config["company_match_scope"] = payload.company_match_scope
        config["max_pages_per_keyword"] = payload.max_pages
    elif domain == "risk_event":
        config["sources"] = [s for s in payload.sources if s.strip()]
        config["headless"] = payload.headless
        config["max_pages"] = payload.max_pages
    elif domain == "research_advisory":
        config["sources"] = [s for s in payload.sources if s.strip()]
        if payload.max_depth:
            config["max_depth"] = payload.max_depth
    return config


def _task_status(task: DatasetCrawlTask) -> dict:
    """JSON 安全的任务状态摘要。"""
    return {
        "taskId": task.task_id,
        "domain": task.domain,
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


def _start_task_execution(task: DatasetCrawlTask) -> None:
    """创建事件队列与取消信号，启动后台执行（run-and-execute 语义）。"""
    event_queue: asyncio.Queue = asyncio.Queue()
    cancel_event = asyncio.Event()
    thread_cancel = threading.Event()

    async def _execute():
        try:
            await _dataset_service.run(task, event_queue, cancel_event, thread_cancel)
        except Exception as exc:
            logger.exception("Dataset crawl task %s failed", task.task_id)
            event_queue.put_nowait(
                make_task_error_event(task.task_id, task.domain, str(exc))
            )
        finally:
            _active_streams.pop(task.task_id, None)

    async_task = asyncio.create_task(_execute())
    _active_streams[task.task_id] = {
        "queue": event_queue,
        "cancel_event": cancel_event,
        "thread_cancel": thread_cancel,
        "async_task": async_task,
        "domain": task.domain,
    }


# ── 域元数据 ───────────────────────────────────────────────────────────

@router.get("/domains")
async def get_domains():
    """四域元数据 + 文件统计 + 投研来源选项。"""
    domains = domain_overview()
    for entry in domains:
        scan = scan_domain_files(entry["key"])
        entry["fileCount"] = scan["stats"]["fileCount"]
        entry["totalSize"] = scan["stats"]["totalSize"]
        entry["totalSizeDisplay"] = scan["stats"]["totalSizeDisplay"]
    return {
        "success": True,
        "domains": domains,
        "investSources": list_invest_sources(),
        "riskEventSources": list_risk_event_sources(),
        "root": str(DATASET_ROOT.resolve()),
    }


# ── 爬虫采集 ───────────────────────────────────────────────────────────

@router.post("/{domain}/crawl/run-and-execute", response_model=DatasetCrawlRunResponse)
async def run_and_execute(domain: str, payload: DatasetCrawlRequest, request: Request):
    """创建并立即执行一个采集任务，返回 taskId。

    前端随后连接 GET /api/v1/dataset/tasks/{taskId}/events 获取实时进度。
    同域已有任务运行 → 409；不支持爬虫的域（法律法规）→ 400。
    """
    try:
        spec = validate_domain(domain)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if spec.crawler_key is None:
        raise HTTPException(
            status_code=400,
            detail=f"数据域 '{spec.label}' 不支持爬虫采集，请使用手动导入",
        )

    config = _build_task_config(domain, payload)
    if config.get("date_start") and config.get("date_end"):
        if config["date_start"] > config["date_end"]:
            raise HTTPException(status_code=400, detail="date_start 不能晚于 date_end")

    stages = build_stages(domain, config)

    try:
        task = _dataset_service.create_task(domain, [s for s, _ in stages], config)
    except DomainBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    _start_task_execution(task)

    return DatasetCrawlRunResponse(
        taskId=task.task_id,
        domain=domain,
        sources=task.sources,
        startedAt=datetime.now(timezone.utc).isoformat(),
    )


@router.get("/tasks/{task_id}/events")
async def stream_task_events(task_id: str, request: Request):
    """任务 SSE 流（支持断线重连：终态任务回放 event_log）。"""
    task = _dataset_service.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"任务不存在: {task_id}")

    async def event_generator():
        # 已结束的任务：回放缓存事件后关闭
        if task.status in {"completed", "failed", "cancelled"}:
            yield ": connected\n\n"
            for event in task.event_log:
                event_name = event.get("event", "message")
                event_data = json.dumps(event.get("data", {}), ensure_ascii=False)
                yield f"event: {event_name}\ndata: {event_data}\n\n"
            return

        # 运行中 / 待执行：挂接实时队列
        stream_entry = _active_streams.get(task_id)
        if stream_entry is None:
            yield (
                "event: task_start\n"
                f"data: {json.dumps({'taskId': task_id, 'domain': task.domain, 'status': task.status}, ensure_ascii=False)}\n\n"
            )
            return

        event_queue: asyncio.Queue = stream_entry["queue"]
        yield ": connected\n\n"

        while True:
            try:
                event = await asyncio.wait_for(event_queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                if await request.is_disconnected():
                    return
                yield ": heartbeat\n\n"
                continue

            event_name = event.get("event", "message")
            event_data = json.dumps(event.get("data", {}), ensure_ascii=False)

            task.push_event(event)

            yield f"event: {event_name}\ndata: {event_data}\n\n"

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


@router.get("/tasks/{task_id}")
async def get_task_status(task_id: str):
    """任务状态与各子阶段结果摘要。"""
    task = _dataset_service.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"任务不存在: {task_id}")
    return _task_status(task)


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str):
    """取消运行中的任务（异步 + 线程取消信号同时置位）。"""
    task = _dataset_service.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"任务不存在: {task_id}")
    if task.status != "running":
        raise HTTPException(
            status_code=400,
            detail=f"任务不在运行中 (status: {task.status})",
        )

    stream_entry = _active_streams.get(task_id)
    if stream_entry:
        stream_entry["cancel_event"].set()
        stream_entry["thread_cancel"].set()
    else:
        # 执行尚未挂接或已结束：直接置任务态
        task.mark_cancelled()

    return {"taskId": task_id, "status": "cancelling"}


@router.get("/tasks")
async def list_tasks(
    limit: int = Query(default=20, ge=1, le=100),
    domain: str | None = Query(default=None),
):
    """最近任务列表（可按域过滤）。"""
    if domain is not None and domain not in DOMAINS:
        raise HTTPException(status_code=404, detail=f"未知数据域 '{domain}'")
    return {"tasks": _dataset_service.list_tasks(limit, domain)}


# ── 手动导入上传 ───────────────────────────────────────────────────────

@router.post("/{domain}/uploads")
async def upload_domain_files(
    domain: str,
    files: list[UploadFile] = File(..., description="要导入的文件（可多选）"),
):
    """手动导入文件到域目录（追加语义，从不清空已有文件）。

    校验：后缀白名单（按域）+ PDF/DOCX 魔数 + 文本可解码 + 50MB 上限。
    全部被拒 → 400（带明细）；部分成功 → 200 且附 rejected 明细。
    """
    try:
        validate_domain(domain)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if not files:
        raise HTTPException(status_code=400, detail="未选择任何文件")

    return await save_uploads(domain, files)


# ── 源文件管理 ─────────────────────────────────────────────────────────

@router.get("/{domain}/files")
async def get_domain_files(domain: str):
    """递归列出域目录文件 + 统计（排除 *.part 临时文件）。"""
    try:
        return scan_domain_files(domain)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/{domain}/files")
async def delete_domain_files(
    domain: str,
    relPath: str | None = Query(default=None, description="要删除的文件相对路径（缺省 = 清空）"),
    confirmed: bool = Query(default=False, description="必须显式传 true"),
):
    """删除单个文件（relPath）或清空域目录（relPath 缺省）。

    - confirmed != true → 400
    - relPath 路径穿越 → 400
    """
    try:
        validate_domain(domain)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    if not confirmed:
        raise HTTPException(status_code=400, detail="缺少 confirmed=true 确认参数")

    if relPath:
        return delete_domain_file(domain, relPath)
    return clear_domain(domain)
