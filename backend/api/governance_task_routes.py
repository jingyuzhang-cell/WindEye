"""监管任务闭环 API — Phase 5

- POST /task/create-from-sampling：抽样批次 → 生成监管任务
- GET  /tasks：任务列表（状态/等级/关键词 + 分页）
- GET  /tasks/{id}：任务详情（含检查结果）
- POST /tasks/{id}/result：提交检查结果 → 名单风险等级回流
- 审计事件：create_supervision_task / submit_supervision_result / update_risk_level
"""

from __future__ import annotations

import threading
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from api.dependencies.permissions import require_permissions
from db import get_db, is_mysql_configured
from db.models import Base
from modules.governance.task import schemas
from modules.governance.task.service import (
    create_tasks_from_batch,
    get_task_detail,
    list_tasks,
    submit_task_result,
)
from services.audit_service import write_operation_log

router = APIRouter(tags=["governance-task"])


# ── dev 内存兜底 ──────────────────────────────────────────────────────

class _DevTaskStore:
    def __init__(self) -> None:
        self.tasks: dict[int, dict[str, Any]] = {}
        self.results: dict[int, list[dict[str, Any]]] = {}
        self._next_id = 1
        self._lock = threading.Lock()


_dev_task_store = _DevTaskStore()


def _use_dev_store() -> bool:
    return not is_mysql_configured()


# ── 表懒创建（幂等）────────────────────────────────────────────────────

_table_ready = False
_table_lock = threading.Lock()


async def _ensure_tables(session: AsyncSession) -> None:
    global _table_ready
    if _table_ready:
        return
    with _table_lock:
        if _table_ready:
            return
        async with session.bind.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        _table_ready = True


def _get_username(request: Request) -> str | None:
    return getattr(request.state, "username", None) or getattr(request.state, "user_id", None)


async def _audit(
    session: AsyncSession,
    request: Request,
    operation_type: str,
    operation_name: str,
    resource_id: str | None = None,
    after_data: dict | None = None,
) -> None:
    try:
        await write_operation_log(
            session,
            operation_type=operation_type,
            username=_get_username(request),
            operation_name=operation_name,
            resource_type="governance_task",
            resource_id=resource_id,
            request_method=request.method,
            request_path=request.url.path,
            ip_address=request.client.host if request.client else None,
            after_data=after_data,
        )
    except Exception:
        pass


# ── 抽样名单 → 生成监管任务 ────────────────────────────────────────────

@router.post("/api/v1/governance/task/create-from-sampling")
async def create_from_sampling(
    payload: schemas.CreateFromSamplingRequest,
    request: Request,
    _principal=Depends(require_permissions(schemas.PERMISSION_CODES["create"])),
):
    if _use_dev_store():
        return {"success": False, "error": "MySQL 未配置，监管任务能力不可用"}

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        result = await create_tasks_from_batch(session, payload.batch_id, _get_username(request))
        if not result.get("success"):
            raise HTTPException(status_code=400, detail=result.get("error", "生成监管任务失败"))

        await _audit(
            session,
            request,
            operation_type="create_supervision_task",
            operation_name="生成监管任务",
            resource_id=result.get("batch_no"),
            after_data={"batch_id": payload.batch_id, "created": result.get("created", 0)},
        )
        return result


# ── 任务列表 ──────────────────────────────────────────────────────────

@router.get("/api/v1/governance/tasks")
async def task_list(
    request: Request,
    status: str | None = Query(default=None, description="pending/running/completed/cancelled"),
    risk_level: int | None = Query(default=None, ge=1, le=5, description="风险等级 1-5"),
    keyword: str | None = Query(default=None, description="主体名称/任务编号关键词"),
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=20, ge=1, le=100),
    _principal=Depends(require_permissions(schemas.PERMISSION_CODES["view"])),
):
    if _use_dev_store():
        return {"total": 0, "data": []}

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        return await list_tasks(session, status, risk_level, keyword, page, pageSize)


# ── 任务详情 ──────────────────────────────────────────────────────────

@router.get("/api/v1/governance/tasks/{task_id}")
async def task_detail(
    task_id: int,
    request: Request,
    _principal=Depends(require_permissions(schemas.PERMISSION_CODES["view"])),
):
    if _use_dev_store():
        raise HTTPException(status_code=404, detail="任务不存在")

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        detail = await get_task_detail(session, task_id)
        if detail is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        return detail


# ── 提交检查结果 ──────────────────────────────────────────────────────

@router.post("/api/v1/governance/tasks/{task_id}/result")
async def submit_result(
    task_id: int,
    payload: schemas.TaskResultRequest,
    request: Request,
    _principal=Depends(require_permissions(schemas.PERMISSION_CODES["submit"])),
):
    if _use_dev_store():
        return {"success": False, "error": "MySQL 未配置，监管任务能力不可用"}

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        result = await submit_task_result(session, task_id, payload, _get_username(request))
        if result is None:
            raise HTTPException(status_code=404, detail="任务不存在")
        if result.get("error"):
            raise HTTPException(status_code=400, detail=result["error"])

        await _audit(
            session,
            request,
            operation_type="submit_supervision_result",
            operation_name="提交检查结果",
            resource_id=result["task"].get("task_no"),
            after_data={
                "check_result": payload.check_result,
                "risk_change": result["result"].get("risk_change"),
            },
        )
        if result.get("risk_updated"):
            await _audit(
                session,
                request,
                operation_type="update_risk_level",
                operation_name="检查结果风险等级回流",
                resource_id=result["task"].get("subject_name"),
                after_data={
                    "risk_before": result.get("risk_before"),
                    "risk_after": result.get("risk_after"),
                },
            )
        return {
            "success": True,
            "task": result["task"],
            "result": result["result"],
            "risk_updated": result.get("risk_updated", False),
            "risk_before": result.get("risk_before"),
            "risk_after": result.get("risk_after"),
        }
