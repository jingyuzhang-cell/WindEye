"""监管任务闭环业务逻辑（Phase 5）。

链路：抽样结果 → 生成监管任务 → 提交检查结果 → 名单风险等级回流 → 审计闭环。
"""

from __future__ import annotations

import random
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import (
    Blacklist,
    SamplingBatch,
    SamplingResult,
    SupervisionResult,
    SupervisionTask,
    Whitelist,
)
from modules.governance.task import schemas

_TASK_STATUSES = {
    schemas.TASK_STATUS_PENDING,
    schemas.TASK_STATUS_RUNNING,
    schemas.TASK_STATUS_COMPLETED,
    schemas.TASK_STATUS_CANCELLED,
}

_CHECK_RESULTS = {
    schemas.CHECK_RESULT_PASS,
    schemas.CHECK_RESULT_WARNING,
    schemas.CHECK_RESULT_VIOLATION,
}

_RISK_CHANGES = {schemas.RISK_INCREASE, schemas.RISK_STABLE, schemas.RISK_DECREASE}


def generate_task_no() -> str:
    """任务编号：TSK-YYYYMMDDHHMMSS-6位随机。"""
    return f"TSK-{datetime.now():%Y%m%d%H%M%S}-{random.randint(100000, 999999)}"


def _serialize_task(task: SupervisionTask, batch_no: str | None = None) -> dict[str, Any]:
    return {
        "id": task.id,
        "task_no": task.task_no,
        "batch_id": task.batch_id,
        "batch_no": batch_no,
        "subject_id": task.subject_id,
        "subject_name": task.subject_name,
        "task_type": task.task_type,
        "risk_level": task.risk_level,
        "status": task.status,
        "handler": task.handler,
        "deadline": task.deadline.strftime("%Y-%m-%d %H:%M:%S") if task.deadline else None,
        "created_by": task.created_by,
        "updated_by": task.updated_by,
        "created_at": task.created_at.strftime("%Y-%m-%d %H:%M:%S") if task.created_at else None,
        "updated_at": task.updated_at.strftime("%Y-%m-%d %H:%M:%S") if task.updated_at else None,
    }


def _serialize_result(result: SupervisionResult) -> dict[str, Any]:
    return {
        "id": result.id,
        "task_id": result.task_id,
        "subject_name": result.subject_name,
        "check_result": result.check_result,
        "risk_change": result.risk_change,
        "description": result.description,
        "attachment": result.attachment,
        "operator": result.operator,
        "created_at": result.created_at.strftime("%Y-%m-%d %H:%M:%S") if result.created_at else None,
    }


async def create_tasks_from_batch(
    session: AsyncSession,
    batch_id: int,
    username: str | None = None,
) -> dict[str, Any]:
    """由抽样批次生成监管任务（每条约一条任务）。"""
    batch = (await session.execute(
        select(SamplingBatch).where(SamplingBatch.id == batch_id)
    )).scalars().first()
    if batch is None:
        return {"success": False, "error": "抽样批次不存在", "created": 0, "task_ids": []}

    # 幂等：同一批次已生成过任务则跳过
    existing = (await session.execute(
        select(SupervisionTask.id).where(SupervisionTask.batch_id == batch_id).limit(1)
    )).scalars().first()
    if existing is not None:
        return {
            "success": True,
            "created": 0,
            "task_ids": [],
            "skipped": True,
            "batch_no": batch.batch_no,
            "message": "该批次已生成过监管任务",
        }

    results = (await session.execute(
        select(SamplingResult).where(SamplingResult.batch_id == batch_id)
    )).scalars().all()
    if not results:
        return {"success": False, "error": "该批次没有抽样结果", "created": 0, "task_ids": []}

    task_ids: list[int] = []
    now = datetime.now()
    for item in results:
        task = SupervisionTask(
            task_no=generate_task_no(),
            batch_id=batch.id,
            subject_id=item.subject_id,
            subject_name=item.subject_name,
            task_type=batch.sample_type if batch.sample_type in ("black", "white") else "black",
            risk_level=item.risk_level,
            status=schemas.TASK_STATUS_PENDING,
            created_by=username,
        )
        session.add(task)
        await session.flush()
        task_ids.append(task.id)

    await session.commit()
    return {
        "success": True,
        "created": len(task_ids),
        "task_ids": task_ids,
        "batch_no": batch.batch_no,
    }


async def list_tasks(
    session: AsyncSession,
    status: str | None = None,
    risk_level: int | None = None,
    keyword: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """任务列表（支持状态/等级/关键词筛选 + 分页）。"""
    base = select(SupervisionTask)
    if status:
        base = base.where(SupervisionTask.status == status)
    if risk_level:
        base = base.where(SupervisionTask.risk_level == risk_level)
    if keyword:
        like = f"%{keyword}%"
        base = base.where(
            SupervisionTask.subject_name.like(like) | SupervisionTask.task_no.like(like)
        )

    count_sub = base.order_by(None).subquery()
    total = (await session.execute(select(func.count()).select_from(count_sub))).scalar() or 0

    rows = (await session.execute(
        base.order_by(SupervisionTask.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )).scalars().all()

    batch_ids = {t.batch_id for t in rows if t.batch_id}
    batch_no_map: dict[int, str] = {}
    if batch_ids:
        batches = (await session.execute(
            select(SamplingBatch.id, SamplingBatch.batch_no)
            .where(SamplingBatch.id.in_(batch_ids))
        )).all()
        batch_no_map = {bid: bno for bid, bno in batches}

    return {
        "total": total,
        "data": [_serialize_task(t, batch_no_map.get(t.batch_id)) for t in rows],
    }


async def get_task_detail(session: AsyncSession, task_id: int) -> dict[str, Any] | None:
    """任务详情（含检查结果列表）。"""
    task = (await session.execute(
        select(SupervisionTask).where(SupervisionTask.id == task_id)
    )).scalars().first()
    if task is None:
        return None

    batch_no = None
    if task.batch_id:
        batch = (await session.execute(
            select(SamplingBatch.batch_no).where(SamplingBatch.id == task.batch_id)
        )).scalars().first()
        batch_no = batch

    results = (await session.execute(
        select(SupervisionResult)
        .where(SupervisionResult.task_id == task_id)
        .order_by(SupervisionResult.id.desc())
    )).scalars().all()

    detail = _serialize_task(task, batch_no)
    detail["results"] = [_serialize_result(r) for r in results]
    return detail


async def submit_task_result(
    session: AsyncSession,
    task_id: int,
    payload: schemas.TaskResultRequest,
    username: str | None = None,
) -> dict[str, Any] | None:
    """提交检查结果：写结果 → 任务完成 → 名单风险等级回流。

    :return: None 表示任务不存在；否则返回 {task, result, risk_updated, risk_before, risk_after}
    """
    task = (await session.execute(
        select(SupervisionTask).where(SupervisionTask.id == task_id)
    )).scalars().first()
    if task is None:
        return None
    if task.status == schemas.TASK_STATUS_COMPLETED:
        return {"error": "任务已完成，不能重复提交检查结果", "task": _serialize_task(task)}

    check_result = payload.check_result
    if check_result not in _CHECK_RESULTS:
        return {"error": f"非法的检查结果：{check_result}", "task": _serialize_task(task)}

    # 风险变化：显式给定优先；否则由检查结果推导
    risk_change = payload.risk_change
    if risk_change is None:
        risk_change = {
            schemas.CHECK_RESULT_VIOLATION: schemas.RISK_INCREASE,
            schemas.CHECK_RESULT_PASS: schemas.RISK_STABLE,
            schemas.CHECK_RESULT_WARNING: schemas.RISK_STABLE,
        }[check_result]
    if risk_change not in _RISK_CHANGES:
        risk_change = schemas.RISK_STABLE

    now = datetime.now()
    result = SupervisionResult(
        task_id=task.id,
        subject_name=task.subject_name,
        check_result=check_result,
        risk_change=risk_change,
        description=payload.description,
        attachment=payload.attachment,
        operator=username,
    )
    session.add(result)

    task.status = schemas.TASK_STATUS_COMPLETED
    task.updated_by = username
    task.updated_at = now

    risk_before: int | None = None
    risk_after: int | None = None
    risk_updated = False

    # ── 回流：黑名单主体（violation→+1 / decrease→-1 / stable→保持）──
    if task.task_type == "black":
        black_row = (await session.execute(
            select(Blacklist).where(
                Blacklist.subject_name == task.subject_name,
                Blacklist.status == 1,
            )
        )).scalars().first()
        if black_row is not None:
            black_row.check_count = (black_row.check_count or 0) + 1
            black_row.last_checked_at = now
            risk_before = black_row.risk_level or 1
            if risk_change == schemas.RISK_INCREASE:
                black_row.risk_level = min((black_row.risk_level or 1) + 1, 5)
            elif risk_change == schemas.RISK_DECREASE:
                black_row.risk_level = max((black_row.risk_level or 1) - 1, 1)
            black_row.updated_by = username
            black_row.updated_at = now
            risk_after = black_row.risk_level
            risk_updated = risk_before != risk_after
    # ── 回流：白名单主体（更新最近检查时间）────────────────────────
    elif task.task_type == "white":
        white_row = (await session.execute(
            select(Whitelist).where(
                Whitelist.subject_name == task.subject_name,
                Whitelist.status == 1,
            )
        )).scalars().first()
        if white_row is not None:
            white_row.last_checked_at = now
            white_row.updated_at = now

    await session.commit()

    return {
        "task": _serialize_task(task),
        "result": _serialize_result(result),
        "risk_updated": risk_updated,
        "risk_before": risk_before,
        "risk_after": risk_after,
    }
