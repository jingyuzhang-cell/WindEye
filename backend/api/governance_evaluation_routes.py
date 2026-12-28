"""合规评价 API — Phase 1B（taskId 驱动）。

- POST /api/v1/governance/tasks/{task_id}/evaluate        执行合规指标综合评价并落库
- GET  /api/v1/governance/tasks/{task_id}/evaluation      读取任务最近一次评价 + 34 指标明细
- GET  /api/v1/governance/indicator-definitions           指标体系只读视图（维度 + 34 指标）
- GET  /api/v1/governance/evaluations                     评价记录列表（分页）

评价数据链：task_id → SupervisionTask → GovernanceAnalysis → 证据包快照(Redis) →
ComplianceIndicatorEngine.compute(34) → 权重聚合 → ComplianceEvaluation + IndicatorResult×34。
不重查 Neo4j；无分析结果或证据包过期时返回明确错误，不硬造分。
"""

from __future__ import annotations

import threading

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from db import get_db, is_mysql_configured
from db.models import Base
from modules.governance.evaluation.service import (
    evaluate_task,
    get_task_evaluation,
    list_evaluations,
    list_indicator_definitions,
)

router = APIRouter(tags=["governance-evaluation"])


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


def _use_mysql() -> bool:
    return is_mysql_configured()


# ── 执行合规评价 ──────────────────────────────────────────────────────

@router.post("/api/v1/governance/tasks/{task_id}/evaluate")
async def evaluate(task_id: int, request: Request):
    if not _use_mysql():
        raise HTTPException(status_code=503, detail="MySQL 未配置，合规评价能力不可用")

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        result = await evaluate_task(session, task_id, _get_username(request))
        if result.get("error"):
            status = {
                "task_not_found": 404,
                "no_analysis": 409,
                "stale": 409,
            }.get(result.get("status"), 400)
            raise HTTPException(status_code=status, detail=result["error"])
        return {"success": True, "data": result}


# ── 读取任务最近一次评价 ───────────────────────────────────────────────

@router.get("/api/v1/governance/tasks/{task_id}/evaluation")
async def evaluation(task_id: int, request: Request):
    if not _use_mysql():
        raise HTTPException(status_code=503, detail="MySQL 未配置，合规评价能力不可用")

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        result = await get_task_evaluation(session, task_id)
        if result is None:
            raise HTTPException(status_code=404, detail="该任务尚未生成合规评价")
        return {"success": True, "data": result}


# ── 指标体系只读视图 ──────────────────────────────────────────────────

@router.get("/api/v1/governance/indicator-definitions")
async def indicator_definitions(request: Request):
    if not _use_mysql():
        raise HTTPException(status_code=503, detail="MySQL 未配置，指标体系不可用")

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        return {"success": True, "data": await list_indicator_definitions(session)}


# ── 评价记录列表 ──────────────────────────────────────────────────────

@router.get("/api/v1/governance/evaluations")
async def evaluations(
    request: Request,
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=20, ge=1, le=100),
):
    if not _use_mysql():
        return {"total": 0, "data": []}

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        return await list_evaluations(session, page=page, page_size=pageSize)
