"""Instruction pipeline API — 多领域微调指令集构建（/dataset/instruction-pipeline 后端）.

统一前缀 ``/api/v1/instruction``，提供：

- 域元数据 + 配置摘要 + 样本统计（GET /domains）
- 语料选择与上传（复用 dataset collection 的 dataset_sources 域目录）
- 分块预览（POST /preview/chunk，不调用 LLM）
- 流水线任务（POST /tasks/run-and-execute + SSE events + status + cancel + list）
- 样本库 CRUD / 分页搜索 / 按域清空 / JSONL·CSV 导入导出

SSE 两步式协议与 /api/v1/dataset 一致（task_start → file_start →
file_classified → chunk_start → sample_saved…→ file_complete → task_complete）。
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import threading
from datetime import datetime, timezone

from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from modules.dataset.collection.domains import DOMAINS
from modules.dataset.collection.services.file_store import save_uploads, scan_domain_files
from modules.dataset.instruction import store
from modules.dataset.instruction.pipeline_service import (
    DomainBusyError,
    FileEntry,
    InstructionPipelineService,
    TaskNotFoundError,
    VALID_DOMAINS,
    load_profile,
    profile_summary,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/instruction", tags=["instruction"])

_pipeline_service = InstructionPipelineService()

# 活动任务的 SSE 事件队列与取消信号（task_id → entry）
_active_streams: dict[str, dict] = {}

# 域 key → 中文标签（与采集页一致）
_DOMAIN_LABELS = {key: spec.label for key, spec in DOMAINS.items()}

# 11 种增强策略中文名（导出/展示用）
_STRATEGY_LABELS = {
    "mga": "MGA风格转换", "counterfactual": "反事实推理", "synonym": "同义替换",
    "paraphrase": "释义改写", "negation": "否定变换", "entity_replace": "实体替换",
    "question_generation": "问题生成", "back_translation": "回译",
    "context_extension": "上下文扩展", "difficulty_scaling": "难度调节",
    "format_transform": "格式转换",
}


# ── 请求模型 ────────────────────────────────────────────────────────────

class FileEntryPayload(BaseModel):
    domain: str = Field(description="语料所在域目录（dataset_sources/<domain>）")
    relPath: str = Field(description="域目录内相对路径")


class ChunkPreviewRequest(BaseModel):
    files: list[FileEntryPayload] = Field(min_length=1, max_length=10)
    sampleCount: int = Field(default=3, ge=1, le=10, description="每文件返回的样例分块数")


class TaskOverrides(BaseModel):
    roundsPerChunk: int | None = Field(default=None, ge=1, le=5)
    generationsPerChunk: int | None = Field(default=None, ge=1, le=10)
    strategies: list[str] | None = Field(default=None, description="增强策略白名单（空 = 全部）")
    criticThreshold: float | None = Field(default=None, ge=0, le=10)
    skipCritic: bool = Field(default=False, description="跳过 Critic 质检门，直接保存全部变体")
    maxChunks: int | None = Field(default=None, ge=1, le=200, description="每文件最多处理分块数")


class RunTaskRequest(BaseModel):
    domain: str = Field(default="auto", description="'auto' 智能路由或固定四域之一")
    files: list[FileEntryPayload] = Field(min_length=1, max_length=50)
    overrides: TaskOverrides = Field(default_factory=TaskOverrides)


class SampleUpdateRequest(BaseModel):
    instruction: str | None = None
    input: str | None = None
    output: str | None = None
    metadata: dict | None = None


class SampleImportRequest(BaseModel):
    content: str = Field(description="JSONL 文本或 CSV 文本（首行表头）")
    format: str = Field(default="jsonl", pattern="^(jsonl|csv)$")


class RunTaskResponse(BaseModel):
    taskId: str
    domain: str
    fileCount: int
    startedAt: str


# ── 辅助 ────────────────────────────────────────────────────────────────

def _to_file_entries(payloads: list[FileEntryPayload]) -> list[FileEntry]:
    return [FileEntry(domain=p.domain, rel_path=p.relPath) for p in payloads]


def _sanitize_csv_cell(value: str) -> str:
    """CSV 防公式注入：以 = + - @ 开头的单元格前置单引号。"""
    text = str(value or "")
    if text.startswith(("=", "+", "-", "@", "\t")):
        return f"'{text}"
    return text


def _start_task_execution(task_id: str) -> None:
    """创建事件队列与取消信号，启动后台执行（run-and-execute 语义）。"""
    task = _pipeline_service.get_task(task_id)
    if task is None:
        raise TaskNotFoundError(task_id)

    event_queue: asyncio.Queue = asyncio.Queue()
    cancel_event = asyncio.Event()

    async def _execute():
        try:
            await _pipeline_service.run(task, event_queue, cancel_event)
        except Exception as exc:  # noqa: BLE001
            logger.exception("Instruction pipeline task %s crashed", task_id)
            event_queue.put_nowait({
                "event": "task_error",
                "data": {"taskId": task_id, "error": str(exc)},
            })
        finally:
            _active_streams.pop(task_id, None)

    async_task = asyncio.create_task(_execute())
    _active_streams[task_id] = {
        "queue": event_queue,
        "cancel_event": cancel_event,
        "async_task": async_task,
        "domain": task.domain,
    }


# ── 域元数据 ────────────────────────────────────────────────────────────

@router.get("/domains")
async def get_domains():
    """四域配置摘要 + 样本统计 + 语料文件数。"""
    sample_stats = store.stats_by_domain()
    domains = []
    for key in VALID_DOMAINS:
        scan = scan_domain_files(key)
        summary = profile_summary(key)
        entry = {
            "key": key,
            "label": _DOMAIN_LABELS.get(key, key),
            **summary,
            "strategyLabels": {
                s: _STRATEGY_LABELS.get(s, s) for s in summary["strategies"]
            },
            "sampleStats": sample_stats.get(key, {"total": 0, "original": 0, "augmented": 0}),
            "fileCount": scan["stats"]["fileCount"],
        }
        domains.append(entry)
    return {
        "success": True,
        "domains": domains,
        "strategyLabels": _STRATEGY_LABELS,
        "activeTask": (active.to_status() if (active := _pipeline_service.active_task()) else None),
    }


# ── 语料（复用 dataset_sources 域目录） ─────────────────────────────────

@router.get("/sources/{domain}/files")
async def get_source_files(domain: str):
    """列出域语料文件（供流水线语料选择）。"""
    try:
        return scan_domain_files(domain)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/sources/{domain}/upload")
async def upload_source_files(
    domain: str,
    files: list[UploadFile] = File(..., description="要导入的语料文件（可多选）"),
):
    """上传语料到域目录（复用手动导入校验：白名单 + 魔数 + 50MB）。"""
    try:
        return await save_uploads(domain, files)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ── 分块预览 ────────────────────────────────────────────────────────────

@router.post("/preview/chunk")
async def preview_chunk(payload: ChunkPreviewRequest):
    """解析 + 智能分块预览（纯本地，不调用 LLM、不路由）。"""
    results = await _pipeline_service.preview_chunks(
        _to_file_entries(payload.files), payload.sampleCount
    )
    return {"success": True, "previews": results}


# ── 流水线任务 ──────────────────────────────────────────────────────────

@router.post("/tasks/run-and-execute", response_model=RunTaskResponse)
async def run_and_execute(payload: RunTaskRequest):
    """创建并立即执行流水线任务，返回 taskId（SSE 见 /tasks/{id}/events）。

    已有任务运行 → 409；域/路径非法 → 400/404。
    """
    try:
        task = _pipeline_service.create_task(
            payload.domain,
            _to_file_entries(payload.files),
            payload.overrides.model_dump(exclude_none=True),
        )
    except DomainBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        message = str(exc)
        status = 404 if "未知数据域" in message else 400
        raise HTTPException(status_code=status, detail=message) from exc

    task.started_at = datetime.now(timezone.utc).isoformat()
    _start_task_execution(task.task_id)

    return RunTaskResponse(
        taskId=task.task_id,
        domain=task.domain,
        fileCount=len(task.files),
        startedAt=task.started_at,
    )


@router.get("/tasks/{task_id}/events")
async def stream_task_events(task_id: str, request: Request):
    """任务 SSE 流（终态任务回放 event_log，支持断线重连）。"""
    task = _pipeline_service.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"任务不存在: {task_id}")

    async def event_generator():
        # 已结束的任务：回放缓存事件后关闭
        if task.status in {"completed", "failed", "cancelled"}:
            yield ": connected\n\n"
            for event in task.event_log:
                yield (
                    f"event: {event.get('event', 'message')}\n"
                    f"data: {json.dumps(event.get('data', {}), ensure_ascii=False)}\n\n"
                )
            return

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

            yield (
                f"event: {event.get('event', 'message')}\n"
                f"data: {json.dumps(event.get('data', {}), ensure_ascii=False)}\n\n"
            )

            if event.get("event") in {"task_complete", "task_error", "task_cancelled"}:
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
    task = _pipeline_service.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"任务不存在: {task_id}")
    return task.to_status()


@router.post("/tasks/{task_id}/cancel")
async def cancel_task(task_id: str):
    """取消运行中的任务。"""
    task = _pipeline_service.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail=f"任务不存在: {task_id}")
    if task.status != "running":
        raise HTTPException(status_code=400, detail=f"任务不在运行中 (status: {task.status})")

    stream_entry = _active_streams.get(task_id)
    if stream_entry:
        stream_entry["cancel_event"].set()
    else:
        task.status = "cancelled"

    return {"taskId": task_id, "status": "cancelling"}


@router.get("/tasks")
async def list_tasks(limit: int = Query(default=20, ge=1, le=100)):
    return {"tasks": _pipeline_service.list_tasks(limit)}


# ── 样本库 ──────────────────────────────────────────────────────────────

def _validate_domain_or_none(domain: str | None) -> None:
    if domain and domain not in VALID_DOMAINS:
        raise HTTPException(
            status_code=404, detail=f"未知数据域 '{domain}'，可选: {sorted(VALID_DOMAINS)}"
        )


@router.get("/samples")
async def list_samples(
    domain: str | None = Query(default=None),
    q: str = Query(default="", max_length=200),
    sampleType: str | None = Query(default=None, alias="type"),
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=20, ge=1, le=200),
):
    """分页搜索样本（域过滤 + 关键词 + 类型）。"""
    _validate_domain_or_none(domain)
    result = store.list_samples(
        domain=domain, q=q.strip(), sample_type=sampleType, page=page, page_size=pageSize
    )
    return {"success": True, **result}


@router.get("/samples/export")
async def export_samples(
    domain: str | None = Query(default=None),
    fmt: str = Query(default="jsonl", pattern="^(jsonl|csv)$"),
):
    """导出样本（jsonl / csv，CSV 防公式注入）。静态段须先于 /samples/{id} 注册。"""
    _validate_domain_or_none(domain)
    samples = store.export_samples(domain)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    base = f"instructions_{domain or 'all'}_{timestamp}"

    if fmt == "csv":
        buffer = io.StringIO()
        buffer.write("﻿")  # noqa: BOM — Excel 打开中文 CSV 兼容
        writer = csv.writer(buffer)
        writer.writerow(["id", "domain", "type", "source", "instruction", "input", "output", "metadata"])
        for s in samples:
            writer.writerow([
                _sanitize_csv_cell(s["id"]), _sanitize_csv_cell(s["domain"]),
                _sanitize_csv_cell(s["type"]), _sanitize_csv_cell(s["source"]),
                _sanitize_csv_cell(s["instruction"]), _sanitize_csv_cell(s["input"]),
                _sanitize_csv_cell(s["output"]),
                _sanitize_csv_cell(json.dumps(s["metadata"], ensure_ascii=False)),
            ])
        return StreamingResponse(
            iter([buffer.getvalue()]),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{base}.csv"'},
        )

    lines = [
        json.dumps(
            {
                "instruction": s["instruction"], "input": s["input"], "output": s["output"],
                "metadata": s["metadata"],
            },
            ensure_ascii=False,
        )
        for s in samples
    ]
    return StreamingResponse(
        iter([("\n".join(lines) + "\n") if lines else ""]),
        media_type="application/x-ndjson; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{base}.jsonl"'},
    )


@router.get("/samples/{sample_id}")
async def get_sample(sample_id: int):
    sample = store.get_sample(sample_id)
    if sample is None:
        raise HTTPException(status_code=404, detail=f"样本不存在: {sample_id}")
    return {"success": True, "sample": sample}


@router.patch("/samples/{sample_id}")
async def update_sample(sample_id: int, payload: SampleUpdateRequest):
    ok = store.update_sample(
        sample_id, payload.instruction, payload.input, payload.output, payload.metadata
    )
    if not ok:
        raise HTTPException(status_code=404, detail=f"样本不存在或无可更新字段: {sample_id}")
    return {"success": True, "sample": store.get_sample(sample_id)}


@router.delete("/samples/{sample_id}")
async def delete_sample(sample_id: int):
    if not store.delete_sample(sample_id):
        raise HTTPException(status_code=404, detail=f"样本不存在: {sample_id}")
    return {"success": True, "deleted": sample_id}


@router.delete("/samples")
async def clear_samples(
    domain: str = Query(description="要清空的域"),
    confirmed: bool = Query(default=False),
):
    """按域清空样本库。"""
    _validate_domain_or_none(domain)
    if not confirmed:
        raise HTTPException(status_code=400, detail="缺少 confirmed=true 确认参数")
    removed = store.delete_samples_by_domain(domain)
    return {"success": True, "domain": domain, "removed": removed}


@router.post("/samples/import")
async def import_samples(
    payload: SampleImportRequest,
    domain: str = Query(description="目标域"),
):
    """导入 JSONL / CSV 样本（可带 metadata；重复样本跳过）。"""
    _validate_domain_or_none(domain)
    rows: list[dict] = []
    try:
        if payload.format == "csv":
            reader = csv.DictReader(io.StringIO(payload.content))
            for row in reader:
                metadata = row.get("metadata")
                rows.append({
                    "instruction": row.get("instruction", ""),
                    "input": row.get("input", ""),
                    "output": row.get("output", ""),
                    "metadata": json.loads(metadata) if metadata else {},
                })
        else:
            for line in payload.content.splitlines():
                line = line.strip().rstrip(",")
                if not line or line.startswith("//"):
                    continue
                if line.startswith("[") and line.endswith("]"):
                    rows.extend(json.loads(line))
                else:
                    rows.append(json.loads(line))
    except (json.JSONDecodeError, csv.Error) as exc:
        raise HTTPException(status_code=400, detail=f"样本内容解析失败: {exc}") from exc

    if not rows:
        raise HTTPException(status_code=400, detail="未解析到任何样本行")

    result = store.import_samples(domain, rows)
    return {"success": True, "domain": domain, **result}
