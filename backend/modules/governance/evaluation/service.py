"""合规评价业务逻辑（Phase 1B）。

调用链（taskId 驱动，不重查 Neo4j）：
  task_id → SupervisionTask(取 subject) → GovernanceAnalysis(按 task_id 取最新) →
  证据包快照(Redis，evidence:{analysis_id}) → ComplianceIndicatorEngine.compute(34 指标) →
  权重聚合(IndicatorDefinition/IndicatorDimension) → ComplianceEvaluation + IndicatorResult×34

无分析结果或证据包过期时不硬造分，返回明确错误。
"""

from __future__ import annotations

import random
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import (
    ComplianceEvaluation,
    GovernanceAnalysis,
    IndicatorDefinition,
    IndicatorDimension,
    IndicatorResult,
    SupervisionTask,
)
from dra_ma.tools.compliance_indicator_engine import ComplianceIndicatorEngine
from services.governance_evidence_service import load_evidence_package

ENGINE_VERSION = "compliance_indicator_engine_v1"


def generate_evaluation_id() -> str:
    return f"EVL-{datetime.now():%Y%m%d%H%M%S}-{random.randint(100000, 999999)}"


def _risk_level(score: float) -> str:
    if score >= 80:
        return "low"
    if score >= 60:
        return "medium"
    return "high"


def _clamp(score: float) -> float:
    return max(0.0, min(100.0, score))


async def _load_definitions(
    session: AsyncSession,
) -> tuple[dict[str, dict[str, Any]], dict[str, float]]:
    """返回 (code→{l1_code,l2_code,l3_name,weight,version}, l1_code→l1_weight)。"""
    defs = (await session.execute(
        select(IndicatorDefinition).where(IndicatorDefinition.status == "active")
    )).scalars().all()
    def_map: dict[str, dict[str, Any]] = {
        d.code: {
            "l1_code": d.l1_code,
            "l2_code": d.l2_code,
            "l3_name": d.l3_name,
            "weight": float(d.weight or 0),
            "version": d.version,
        }
        for d in defs
    }
    l1_weights: dict[str, float] = {}
    for d in (await session.execute(
        select(IndicatorDimension).where(IndicatorDimension.level == "l1")
    )).scalars().all():
        l1_weights[d.code] = float(d.weight or 0)
    return def_map, l1_weights


def _aggregate(
    indicators: list[dict],
    def_map: dict[str, dict[str, Any]],
    l1_weights: dict[str, float],
) -> tuple[float, dict[str, float]]:
    """权重聚合：L1_score = Σ(w3×final)/Σ(w3)；total = Σ(w1×L1_score)/Σ(w1)。"""
    l1_num: dict[str, float] = {}
    l1_den: dict[str, float] = {}
    for ind in indicators:
        code = ind.get("id")
        meta = def_map.get(code)  # type: ignore[arg-type]
        if meta is None:
            continue
        l1_code = meta["l1_code"]
        w = meta["weight"]
        final = _clamp(float(ind.get("objective") or 0))
        l1_num[l1_code] = l1_num.get(l1_code, 0.0) + w * final
        l1_den[l1_code] = l1_den.get(l1_code, 0.0) + w
    l1_scores = {c: (l1_num[c] / l1_den[c] if l1_den.get(c) else 0.0) for c in l1_num}
    total_num = 0.0
    total_den = 0.0
    for code, score in l1_scores.items():
        w = l1_weights.get(code, 0.0)
        total_num += w * score
        total_den += w
    total = total_num / total_den if total_den else 0.0
    return round(total, 2), l1_scores


def _serialize_evaluation(ev: ComplianceEvaluation) -> dict[str, Any]:
    return {
        "id": ev.id,
        "evaluationId": ev.evaluation_id,
        "taskId": ev.task_id,
        "analysisId": ev.analysis_id,
        "subjectId": ev.subject_id,
        "subjectName": ev.subject_name,
        "totalScore": float(ev.total_score) if ev.total_score is not None else None,
        "riskLevel": ev.risk_level,
        "engineVersion": ev.engine_version,
        "indicatorDefinitionVersion": ev.indicator_definition_version,
        "ruleVersion": ev.rule_version,
        "createdBy": ev.created_by,
        "evaluatedAt": ev.evaluated_at.strftime("%Y-%m-%d %H:%M:%S") if ev.evaluated_at else None,
    }


async def evaluate_task(
    session: AsyncSession,
    task_id: int,
    username: str | None = None,
) -> dict[str, Any]:
    """执行合规评价并落库。返回 {success, ...} 或 {error, status}。"""
    task = (await session.execute(
        select(SupervisionTask).where(SupervisionTask.id == task_id)
    )).scalars().first()
    if task is None:
        return {"error": "任务不存在", "status": "task_not_found"}

    analysis = (await session.execute(
        select(GovernanceAnalysis)
        .where(GovernanceAnalysis.task_id == task_id)
        .order_by(GovernanceAnalysis.id.desc())
        .limit(1)
    )).scalars().first()
    if analysis is None:
        return {"error": "该任务尚未执行协同监管分析，暂无证据包可评价", "status": "no_analysis"}

    package = load_evidence_package(analysis.analysis_id)
    if package is None:
        return {"error": "证据子图快照已过期或未产出，请重新执行协同监管", "status": "stale"}

    indicators = ComplianceIndicatorEngine.compute(
        package.get("nodes") or [],
        package.get("edges") or [],
        package.get("risk_paths") or [],
        package.get("compliance_matches") or [],
        package.get("evidence_chains"),
        package.get("risk_scores"),
    )

    def_map, l1_weights = await _load_definitions(session)
    total_score, _l1_scores = _aggregate(indicators, def_map, l1_weights)
    risk_level = _risk_level(total_score)

    # 记录本次评价使用的指标定义版本（冻结 v1 后新建版本递增，历史评价可追溯）
    definition_version = max((m["version"] for m in def_map.values()), default=1)

    evaluation_id = generate_evaluation_id()
    session.add(ComplianceEvaluation(
        evaluation_id=evaluation_id,
        task_id=task_id,
        analysis_id=analysis.analysis_id,
        subject_id=task.subject_id,
        subject_name=task.subject_name,
        total_score=total_score,
        risk_level=risk_level,
        engine_version=ENGINE_VERSION,
        indicator_definition_version=definition_version,
        rule_version=None,
        created_by=username,
    ))
    await session.flush()

    for ind in indicators:
        code = ind.get("id")
        meta = def_map.get(code)  # type: ignore[arg-type]
        final = _clamp(float(ind.get("objective") or 0))
        session.add(IndicatorResult(
            evaluation_id=evaluation_id,
            indicator_code=code,
            l1_code=meta["l1_code"] if meta else None,
            l2_code=meta["l2_code"] if meta else None,
            l3_name=meta["l3_name"] if meta else ind.get("l3"),
            category=ind.get("category"),
            objective_score=round(float(ind.get("objective") or 0), 2),
            subjective_adjust=0,
            final_score=round(final, 2),
            evidence=ind.get("evidence"),
            definition_version=meta["version"] if meta else 1,
        ))

    await session.commit()
    return {
        "success": True,
        "evaluationId": evaluation_id,
        "taskId": task_id,
        "taskNo": task.task_no,
        "subjectName": task.subject_name,
        "totalScore": total_score,
        "riskLevel": risk_level,
        "engineVersion": ENGINE_VERSION,
        "indicatorDefinitionVersion": definition_version,
        "ruleVersion": None,
        "indicators": indicators,
    }


async def get_task_evaluation(
    session: AsyncSession,
    task_id: int,
) -> dict[str, Any] | None:
    """读取任务最近一次评价 + 34 指标明细（含主观修正审计字段）。"""
    ev = (await session.execute(
        select(ComplianceEvaluation)
        .where(ComplianceEvaluation.task_id == task_id)
        .order_by(ComplianceEvaluation.id.desc())
        .limit(1)
    )).scalars().first()
    if ev is None:
        return None

    results = (await session.execute(
        select(IndicatorResult)
        .where(IndicatorResult.evaluation_id == ev.evaluation_id)
        .order_by(IndicatorResult.id)
    )).scalars().all()

    payload = _serialize_evaluation(ev)
    payload["indicators"] = [
        {
            "indicatorCode": r.indicator_code,
            "l1Code": r.l1_code,
            "l2Code": r.l2_code,
            "l3Name": r.l3_name,
            "category": r.category,
            "objectiveScore": float(r.objective_score) if r.objective_score is not None else None,
            "subjectiveAdjust": float(r.subjective_adjust) if r.subjective_adjust is not None else 0,
            "adjustmentReason": r.adjustment_reason,
            "adjustedBy": r.adjusted_by,
            "adjustedAt": r.adjusted_at.strftime("%Y-%m-%d %H:%M:%S") if r.adjusted_at else None,
            "finalScore": float(r.final_score) if r.final_score is not None else None,
            "evidence": r.evidence,
            "definitionVersion": r.definition_version,
        }
        for r in results
    ]
    return payload


async def list_indicator_definitions(session: AsyncSession) -> dict[str, Any]:
    """指标体系只读视图：维度层级 + 34 个三级指标。"""
    dims = (await session.execute(
        select(IndicatorDimension).order_by(IndicatorDimension.sort_order)
    )).scalars().all()
    defs = (await session.execute(
        select(IndicatorDefinition)
        .where(IndicatorDefinition.status == "active")
        .order_by(IndicatorDefinition.sort_order)
    )).scalars().all()

    dim_name = {d.code: d.name for d in dims}
    dim_weight = {
        d.code: float(d.weight) if d.weight is not None else None for d in dims
    }
    return {
        "dimensions": [
            {
                "level": d.level,
                "code": d.code,
                "name": d.name,
                "parentCode": d.parent_code,
                "weight": dim_weight.get(d.code),
            }
            for d in dims
        ],
        "indicators": [
            {
                "code": d.code,
                "l1Code": d.l1_code,
                "l2Code": d.l2_code,
                "l1Name": dim_name.get(d.l1_code, d.l1_code),
                "l2Name": dim_name.get(d.l2_code, d.l2_code),
                "l3Name": d.l3_name,
                "category": d.category,
                "weight": float(d.weight) if d.weight is not None else None,
                "baseScore": d.base_score,
                "version": d.version,
                "status": d.status,
            }
            for d in defs
        ],
    }


async def list_evaluations(
    session: AsyncSession,
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """评价记录列表（任务编号 | 主体 | 综合分 | 风险等级 | 时间）。"""
    base = select(ComplianceEvaluation)
    total = (await session.execute(
        select(func.count()).select_from(base.order_by(None).subquery())
    )).scalar() or 0
    rows = (await session.execute(
        base.order_by(ComplianceEvaluation.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )).scalars().all()

    task_nos: dict[int, str] = {}
    task_ids = {r.task_id for r in rows if r.task_id}
    if task_ids:
        for t in (await session.execute(
            select(SupervisionTask.id, SupervisionTask.task_no)
            .where(SupervisionTask.id.in_(task_ids))
        )).all():
            task_nos[t[0]] = t[1]

    return {
        "total": total,
        "data": [
            {
                **_serialize_evaluation(r),
                "taskNo": task_nos.get(r.task_id),
            }
            for r in rows
        ],
    }
