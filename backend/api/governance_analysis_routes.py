"""协同治理分析运行 API（governance_run）。

- POST   /api/v1/governance/analyses                   创建分析运行
- GET    /api/v1/governance/analyses/{analysis_id}     查询运行状态（刷新后恢复）
- PATCH  /api/v1/governance/analyses/{analysis_id}     更新阶段/步骤状态
- GET    /api/v1/governance/analyses                   当前用户分析列表
- GET    /api/v1/governance/cache-stats                缓存观测指标（管理后台）
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from db import get_db, is_mysql_configured
from db.models import Base
from services.governance_analysis_service import (
    create_analysis,
    get_analysis,
    list_analyses,
    update_analysis,
)
from services.governance_cache_service import gov_cache_stats
from services.governance_evidence_service import (
    build_evidence_summary,
    save_evidence_package,
)

router = APIRouter(prefix="/api/v1/governance", tags=["governance-analysis"])

_table_ready = False


async def _ensure_tables(session: AsyncSession) -> None:
    global _table_ready
    if _table_ready:
        return
    import threading

    _lock = threading.Lock()
    with _lock:
        if _table_ready:
            return
        async with session.bind.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        _table_ready = True


def _get_username(request: Request) -> str:
    return getattr(request.state, "username", None) or "anonymous"


def _get_workspace(request: Request) -> str:
    return getattr(request.state, "workspace", None) or "default"


class CreateAnalysisRequest(BaseModel):
    source: str = Field(default="uploaded_docs", description="数据源")
    workspace: str = Field(default="default", description="工作区")
    dataVersion: int = Field(default=1, ge=1, description="数据版本快照")
    taskId: int | None = Field(default=None, description="关联监管任务 ID")


class StepPatch(BaseModel):
    stage: str | None = Field(default=None, description="推进到的阶段")
    status: str | None = Field(default=None, description="整体状态 created/running/completed/failed")
    step: str | None = Field(default=None, description="步骤名 identify/subgraph/community/transmission/report")
    stepPatch: dict[str, Any] | None = Field(default=None, description="步骤状态补丁 {status,summary,cached}")
    resultRef: str | None = Field(default=None, description="最终结果引用")
    taskId: int | None = Field(default=None, description="关联监管任务 ID")
    subgraphRef: str | None = Field(default=None, description="证据子图快照 Redis key")
    subgraphHash: str | None = Field(default=None, description="证据子图指纹")
    evidencePackage: dict[str, Any] | None = Field(default=None, description="证据包摘要")
    communityResult: dict[str, Any] | None = Field(default=None, description="群体发现结果")
    transmissionResult: dict[str, Any] | None = Field(default=None, description="风险传导结果")


@router.post("/analyses")
async def create_governance_analysis(request: Request, payload: CreateAnalysisRequest):
    if not is_mysql_configured():
        raise HTTPException(status_code=503, detail="MySQL 未配置，分析运行不可用")
    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        row = await create_analysis(
            session,
            username=_get_username(request),
            workspace=payload.workspace,
            source=payload.source,
            data_version=payload.dataVersion,
            task_id=payload.taskId,
        )
        return {"success": True, "data": row}


@router.get("/analyses/{analysis_id}")
async def get_governance_analysis(analysis_id: str, request: Request):
    if not is_mysql_configured():
        raise HTTPException(status_code=503, detail="MySQL 未配置，分析运行不可用")
    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        row = await get_analysis(session, analysis_id, _get_workspace(request))
        if row is None:
            raise HTTPException(status_code=404, detail=f"分析运行不存在：{analysis_id}")
        return {"success": True, "data": row}


@router.get("/analyses/{analysis_id}/results")
async def get_governance_analysis_results(analysis_id: str, request: Request):
    """一键分析产物（子图/群体/传导/报告），供前端面板回填；运行完成后生成。"""
    from services.governance_run_service import get_analysis_results

    payload = get_analysis_results(analysis_id, workspace=_get_workspace(request))
    if payload is None:
        raise HTTPException(status_code=404, detail="分析结果不存在（一键分析完成后生成）")
    return {"success": True, "data": payload}


@router.patch("/analyses/{analysis_id}")
async def patch_governance_analysis(analysis_id: str, payload: StepPatch, request: Request):
    if not is_mysql_configured():
        raise HTTPException(status_code=503, detail="MySQL 未配置，分析运行不可用")
    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        row = await update_analysis(
            session,
            analysis_id,
            current_stage=payload.stage,
            status=payload.status,
            step_name=payload.step,
            step_patch=payload.stepPatch,
            result_ref=payload.resultRef,
            task_id=payload.taskId,
            subgraph_ref=payload.subgraphRef,
            subgraph_hash=payload.subgraphHash,
            evidence_package=payload.evidencePackage,
            community_result=payload.communityResult,
            transmission_result=payload.transmissionResult,
        )
        if row is None:
            raise HTTPException(status_code=404, detail=f"分析运行不存在：{analysis_id}")
        return {"success": True, "data": row}


class EvidencePackageRequest(BaseModel):
    nodes: list[dict[str, Any]] = Field(default_factory=list, description="证据子图节点")
    edges: list[dict[str, Any]] = Field(default_factory=list, description="证据子图关系")
    riskPaths: list[dict[str, Any]] | None = Field(default=None, description="风险路径")
    complianceMatches: list[dict[str, Any]] | None = Field(default=None, description="合规匹配（当前流程可空）")
    evidenceChains: dict[str, Any] | None = Field(default=None, description="证据链（当前流程可空）")
    riskScores: dict[str, Any] | None = Field(default=None, description="风险评分（当前流程可空）")


@router.post("/analyses/{analysis_id}/evidence-package")
async def save_evidence_package_route(analysis_id: str, payload: EvidencePackageRequest, request: Request):
    """保存证据子图快照（Redis 全量 + MySQL 摘要）。

    协同监管「风险传导」步产出子图后调用一次；后续合规评价 evaluate(taskId)
    按 analysis_id 从 Redis 恢复快照，禁止重查 Neo4j。
    """
    if not is_mysql_configured():
        raise HTTPException(status_code=503, detail="MySQL 未配置，证据包快照不可用")

    package = {
        "nodes": payload.nodes or [],
        "edges": payload.edges or [],
        "risk_paths": payload.riskPaths or [],
        "compliance_matches": payload.complianceMatches or [],
        "evidence_chains": payload.evidenceChains,
        "risk_scores": payload.riskScores,
    }
    saved = save_evidence_package(analysis_id, package)
    if saved is None:
        raise HTTPException(status_code=503, detail="Redis 不可用，证据包快照落盘失败")
    subgraph_ref, subgraph_hash = saved
    summary = build_evidence_summary(package)

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        row = await update_analysis(
            session,
            analysis_id,
            subgraph_ref=subgraph_ref,
            subgraph_hash=subgraph_hash,
            evidence_package=summary,
        )
        if row is None:
            raise HTTPException(status_code=404, detail=f"分析运行不存在：{analysis_id}")
        return {"success": True, "data": {"subgraphRef": subgraph_ref, "subgraphHash": subgraph_hash, "evidencePackage": summary}}


@router.get("/analyses")
async def list_governance_analyses(
    request: Request,
    limit: int = Query(default=20, ge=1, le=100),
):
    if not is_mysql_configured():
        return {"success": True, "data": []}
    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        rows = await list_analyses(session, _get_username(request), _get_workspace(request), limit)
        return {"success": True, "data": rows}


@router.get("/cache-stats")
async def governance_cache_stats():
    """治理缓存观测指标（Redis 状态 / 命中率 / 降级次数等）。"""
    return {"success": True, "data": gov_cache_stats()}


# ── Phase 3：一键自动编排（POST run 立即返回 + GET SSE 事件）────────────


class RunAnalysisRequest(BaseModel):
    seedNames: list[str] = Field(default_factory=list, description="种子主体名称")
    seedIds: list[str] = Field(default_factory=list, description="种子图谱节点 ID")
    force: bool = Field(default=False, description="true 时 subgraph/community/transmission/report 全部重算")


@router.post("/analyses/{analysis_id}/run")
async def run_governance_analysis(analysis_id: str, payload: RunAnalysisRequest, request: Request):
    """启动一次自动编排（identify 由上传触发，此处为 subgraph→并行→黑名单→报告）。

    立即返回 runId；进度经 GET /analyses/{analysis_id}/events?runId= 以 SSE 推送。
    """
    from services.governance_run_service import get_run, start_run

    seed_names = [s.strip() for s in (payload.seedNames or []) if s and s.strip()]
    seed_ids = [s.strip() for s in (payload.seedIds or []) if s and s.strip()]
    if not seed_names and not seed_ids:
        raise HTTPException(status_code=400, detail="seedNames 或 seedIds 至少填写一个")
    run_state = start_run(
        analysis_id,
        workspace=_get_workspace(request),
        username=_get_username(request),
        seed_names=seed_names,
        seed_ids=seed_ids,
        force=payload.force,
    )
    return {"success": True, "data": get_run(run_state["runId"])}


@router.get("/analyses/{analysis_id}/events")
async def stream_governance_analysis_events(
    analysis_id: str,
    request: Request,
    runId: str | None = Query(default=None, description="运行 ID（启动 run 时返回）"),
):
    """SSE 事件流：先回放历史事件，再实时推送（原生 EventSource 可用）。"""
    from fastapi.responses import StreamingResponse
    from services.governance_event_bus import event_bus

    target_run_id = runId or analysis_id

    async def _event_stream():
        # 1) 回放历史（断线重连/刷新后补齐）
        last_seq: str | None = None
        history = await event_bus.get_history(target_run_id)
        for seq, event in history:
            payload = json.dumps(event, ensure_ascii=False, default=str)
            yield f"id: {seq}\nevent: {event.get('event', 'message')}\ndata: {payload}\n\n"
            last_seq = seq
        # 2) 实时等待
        while True:
            if await request.is_disconnected():
                break
            item = await event_bus.wait_event(target_run_id, last_seq, timeout_seconds=15.0)
            if item is None:
                yield ": keep-alive\n\n"
                continue
            seq, event = item
            payload = json.dumps(event, ensure_ascii=False, default=str)
            yield f"id: {seq}\nevent: {event.get('event', 'message')}\ndata: {payload}\n\n"
            last_seq = seq
            if event.get("event") in {"analysis.completed", "analysis.failed"}:
                break

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
