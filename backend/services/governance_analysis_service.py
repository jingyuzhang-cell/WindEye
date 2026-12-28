"""协同治理分析运行服务（governance_run）。

- MySQL 表 governance_analysis 保存最终运行记录（analysis_id / 用户 / 阶段 / 状态 / data_version）；
- Redis（治理缓存服务）保存运行时步骤状态（快路径）；
- 前端只保存 analysisId，刷新后通过 GET /analyses/{analysis_id} 恢复真实执行状态。
"""

from __future__ import annotations

import random
import string
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import GovernanceAnalysis
from services.governance_cache_service import (
    TTL,
    gov_get,
    gov_key,
    gov_set,
)


def generate_analysis_id() -> str:
    """生成分析ID：gov_YYYYMMDDHHMMSS_6位随机。"""
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    suffix = "".join(random.SystemRandom().choices(string.ascii_lowercase + string.digits, k=6))
    return f"gov_{ts}_{suffix}"


DEFAULT_STEPS: dict[str, dict[str, Any]] = {
    "identify": {"status": "pending"},
    "subgraph": {"status": "pending"},
    "community": {"status": "pending"},
    "transmission": {"status": "pending"},
    "report": {"status": "pending"},
}


async def create_analysis(
    session: AsyncSession,
    username: str,
    workspace: str = "default",
    source: str = "uploaded_docs",
    data_version: int = 1,
    task_id: int | None = None,
) -> dict[str, Any]:
    """创建一次协同治理分析运行。返回序列化记录。"""
    analysis_id = generate_analysis_id()
    row = GovernanceAnalysis(
        analysis_id=analysis_id,
        username=username,
        workspace=workspace,
        source=source,
        current_stage="identify",
        status="created",
        data_version=data_version,
        task_id=task_id,
        steps=DEFAULT_STEPS,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    payload = _serialize(row)
    # 运行时快照写入治理缓存（task_completed TTL）
    gov_set(
        gov_key("analysis", workspace, analysis_id),
        payload,
        ttl=TTL["task_completed"],
    )
    return payload


async def update_analysis(
    session: AsyncSession,
    analysis_id: str,
    *,
    current_stage: str | None = None,
    status: str | None = None,
    step_name: str | None = None,
    step_patch: dict[str, Any] | None = None,
    steps_patch: dict[str, dict[str, Any]] | None = None,
    result_ref: str | None = None,
    task_id: int | None = None,
    subgraph_ref: str | None = None,
    subgraph_hash: str | None = None,
    evidence_package: dict[str, Any] | None = None,
    community_result: dict[str, Any] | None = None,
    transmission_result: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """更新分析运行状态（阶段推进 / 步骤状态 / 整体状态 / 结果持久化）。"""
    row = (await session.execute(
        select(GovernanceAnalysis).where(GovernanceAnalysis.analysis_id == analysis_id)
    )).scalars().first()
    if row is None:
        return None

    if current_stage is not None:
        row.current_stage = current_stage
    if status is not None:
        row.status = status
    if result_ref is not None:
        row.result_ref = result_ref
    if task_id is not None:
        row.task_id = task_id
    if subgraph_ref is not None:
        row.subgraph_ref = subgraph_ref
    if subgraph_hash is not None:
        row.subgraph_hash = subgraph_hash
    if evidence_package is not None:
        row.evidence_package = evidence_package
    if community_result is not None:
        row.community_result = community_result
    if transmission_result is not None:
        row.transmission_result = transmission_result
    if step_name and step_patch is not None:
        steps = dict(row.steps or {})
        merged = dict(steps.get(step_name) or {})
        merged.update(step_patch)
        steps[step_name] = merged
        row.steps = steps
    if steps_patch:
        # 批量步骤补丁（如运行结束时一次性写入各步骤服务端计时）
        steps = dict(row.steps or {})
        for _step, _patch in steps_patch.items():
            if not _patch:
                continue
            merged = dict(steps.get(_step) or {})
            merged.update(_patch)
            steps[_step] = merged
        row.steps = steps
    row.updated_at = datetime.utcnow()
    await session.commit()
    await session.refresh(row)
    payload = _serialize(row)
    gov_set(
        gov_key("analysis", row.workspace, analysis_id),
        payload,
        ttl=TTL["task_completed"],
    )
    return payload


async def get_analysis(
    session: AsyncSession,
    analysis_id: str,
    workspace: str = "default",
) -> dict[str, Any] | None:
    """优先读缓存快路径，否则读 MySQL。"""
    cached = gov_get(gov_key("analysis", workspace, analysis_id))
    if isinstance(cached, dict) and cached.get("analysisId"):
        return cached
    row = (await session.execute(
        select(GovernanceAnalysis).where(GovernanceAnalysis.analysis_id == analysis_id)
    )).scalars().first()
    if row is None:
        return None
    return _serialize(row)


async def list_analyses(
    session: AsyncSession,
    username: str,
    workspace: str = "default",
    limit: int = 20,
) -> list[dict[str, Any]]:
    """列出当前用户的分析运行（多用户隔离）。"""
    rows = (await session.execute(
        select(GovernanceAnalysis)
        .where(GovernanceAnalysis.username == username, GovernanceAnalysis.workspace == workspace)
        .order_by(GovernanceAnalysis.id.desc())
        .limit(limit)
    )).scalars().all()
    return [_serialize(r) for r in rows]


def _serialize(row: GovernanceAnalysis) -> dict[str, Any]:
    def _fmt(dt: datetime | None) -> str | None:
        return (dt + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S") if dt else None

    return {
        "analysisId": row.analysis_id,
        "username": row.username,
        "workspace": row.workspace,
        "source": row.source,
        "currentStage": row.current_stage,
        "status": row.status,
        "dataVersion": row.data_version,
        "steps": row.steps or {},
        "resultRef": row.result_ref,
        "taskId": row.task_id,
        "subgraphRef": row.subgraph_ref,
        "subgraphHash": row.subgraph_hash,
        "evidencePackage": row.evidence_package,
        "createdAt": _fmt(row.created_at),
        "updatedAt": _fmt(row.updated_at),
    }
