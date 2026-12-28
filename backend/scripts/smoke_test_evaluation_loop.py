"""合规评价闭环 smoke test（Phase 1 基线验收第 4/5 条）。

验证：
  A. 正常链路：task + analysis + 证据包 → evaluate_task → 1 条 ComplianceEvaluation +
     34 条 IndicatorResult；且 total_score 可由数据库里 34 条 final_score 按权重重算得到。
  B. 失败场景 1（无分析）：task 无 analysis → 返回 no_analysis，不落任何评价/结果。
  C. 失败场景 2（快照缺失）：task + analysis 但无证据包 → 返回 stale，不落任何评价/结果。

说明：本环境 Redis 未启用且无 redis-server，脚本用一个进程内内存字典替换
core.redis_client 的 get/setex，以走通真实的 save/load 证据包 → evaluate 全链路
（仅 Redis socket 被替换，业务逻辑与 SQL 落库为真实路径）。测试数据用后清理。

运行：backend/venv/Scripts/python.exe scripts/smoke_test_evaluation_loop.py
退出码：0 = 全部通过；1 = 存在失败。
"""

from __future__ import annotations

import asyncio
import io
import sys
from datetime import datetime
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

BACKEND_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_DIR))

# 1. 先加载 .env，确保 core.redis_client / db 在导入时读到环境变量
from dotenv import load_dotenv  # noqa: E402

load_dotenv(BACKEND_DIR / ".env")

# 2. 进程内内存 Redis 替换（真实 Redis 未启用）
import core.redis_client as redis_client  # noqa: E402


class _MemRedis:
    def __init__(self) -> None:
        self._d: dict[str, str] = {}

    def ping(self) -> bool:
        return True

    def setex(self, key: str, ttl: int, value: str) -> bool:
        self._d[key] = value
        return True

    def get(self, key: str) -> str | None:
        return self._d.get(key)

    def delete(self, key: str) -> bool:
        self._d.pop(key, None)
        return True


_mem = _MemRedis()
redis_client.REDIS_ENABLED = True
redis_client.get_redis = lambda: _mem  # type: ignore[assignment]

from sqlalchemy import delete, select  # noqa: E402

from db import get_db  # noqa: E402
from db.models import (  # noqa: E402
    ComplianceEvaluation,
    GovernanceAnalysis,
    IndicatorDefinition,
    IndicatorDimension,
    IndicatorResult,
    SupervisionTask,
)
from modules.governance.evaluation.service import evaluate_task  # noqa: E402
from services.governance_evidence_service import save_evidence_package  # noqa: E402


def _evidence_package() -> dict:
    return {
        "nodes": [
            {"id": "n1", "labels": ["Company"],
             "properties": {"name": "测试主体", "source": "authority", "type": "Company", "reg_status": "存续"}},
            {"id": "n2", "labels": ["Person"], "properties": {"name": "张三", "type": "Person"}},
            {"id": "n3", "labels": ["Event"], "properties": {"name": "事件A", "type": "Event"}},
            {"id": "n4", "labels": ["Law"], "properties": {"name": "法规X", "type": "Law"}},
        ],
        "edges": [
            {"source": "n1", "target": "n2", "type": "CONTROLS"},
            {"source": "n1", "target": "n3", "type": "INVOLVED_IN"},
            {"source": "n3", "target": "n4", "type": "VIOLATES"},
        ],
        "risk_paths": [
            {"path_text": "n1 -> n2 -> n3 -> n4", "path_description": "风险传导路径"},
        ],
        "compliance_matches": [
            {"rule": "r1", "confidence": 0.8},
        ],
        "evidence_chains": {
            "chains": [{"confidence": 0.9, "verifier_score": 0.85}],
            "overall_confidence": 0.9,
        },
        "risk_scores": {"final_overall": 45, "base_overall": 50},
    }


async def _recompute_total(session, evaluation_id: str) -> float:
    """由数据库里 34 条 indicator_result 按权重重算综合分（复刻 _aggregate）。"""
    results = (await session.execute(
        select(IndicatorResult).where(IndicatorResult.evaluation_id == evaluation_id)
    )).scalars().all()
    defs = (await session.execute(
        select(IndicatorDefinition).where(IndicatorDefinition.status == "active")
    )).scalars().all()
    l1ws = (await session.execute(
        select(IndicatorDimension).where(IndicatorDimension.level == "l1")
    )).scalars().all()

    def_map = {d.code: (d.l1_code, float(d.weight or 0)) for d in defs}
    l1_weights = {d.code: float(d.weight or 0) for d in l1ws}

    l1_num: dict[str, float] = {}
    l1_den: dict[str, float] = {}
    for r in results:
        meta = def_map.get(r.indicator_code)
        if meta is None:
            continue
        l1_code, w = meta
        final = float(r.final_score or 0)
        l1_num[l1_code] = l1_num.get(l1_code, 0.0) + w * final
        l1_den[l1_code] = l1_den.get(l1_code, 0.0) + w
    l1_scores = {c: (l1_num[c] / l1_den[c]) for c in l1_num if l1_den.get(c)}
    total_num = sum(l1_weights.get(c, 0.0) * s for c, s in l1_scores.items())
    total_den = sum(l1_weights.get(c, 0.0) for c in l1_scores)
    return round(total_num / total_den, 2) if total_den else 0.0


async def main() -> int:
    db = get_db()
    failures: list[str] = []
    created_tasks: list[int] = []
    created_analyses: list[str] = []
    total = 0

    def ok(name: str, cond: bool, detail: str = "") -> None:
        nonlocal total
        total += 1
        mark = "PASS" if cond else "FAIL"
        print(f"  [{mark}] {name}" + (f"  → {detail}" if detail else ""))
        if not cond:
            failures.append(name)

    async with db._session_factory() as session:
        ts = datetime.now().strftime("%Y%m%d%H%M%S%f")

        # ── A. 正常链路 ──────────────────────────────────────────────
        task = SupervisionTask(
            task_no=f"TSK-SMOKE-{ts}-A",
            subject_name="测试主体（闭环验收）",
            task_type="black",
            risk_level=3,
            status="running",
            created_by="smoke_test",
        )
        session.add(task)
        await session.flush()
        created_tasks.append(task.id)

        analysis = GovernanceAnalysis(
            analysis_id=f"gov_smoke_{ts}_A",
            username="smoke_test",
            source="supervision_task",
            current_stage="report",
            status="completed",
            task_id=task.id,
        )
        session.add(analysis)
        await session.flush()
        created_analyses.append(analysis.analysis_id)

        ref = save_evidence_package(analysis.analysis_id, _evidence_package())
        ok("证据包写入 Redis(内存)", ref is not None)
        analysis.subgraph_ref = ref[0] if ref else None
        analysis.subgraph_hash = ref[1] if ref else None
        await session.flush()

        result = await evaluate_task(session, task.id, "smoke_test")
        ok("evaluate_task 无错误返回", "error" not in result, str(result.get("error")))
        eval_id = result.get("evaluationId")
        total_score = result.get("totalScore")
        ok("返回 evaluationId", bool(eval_id), str(eval_id))
        ok("返回 totalScore", total_score is not None, str(total_score))

        eval_count = (await session.execute(
            select(ComplianceEvaluation).where(ComplianceEvaluation.task_id == task.id)
        )).scalars().all()
        ok("ComplianceEvaluation = 1 条", len(eval_count) == 1, f"实际 {len(eval_count)}")
        if eval_count:
            ok("记录 indicator_definition_version = 1",
               eval_count[0].indicator_definition_version == 1,
               str(eval_count[0].indicator_definition_version))
            ok("记录 rule_version 为空（Phase 2B 前）",
               eval_count[0].rule_version is None,
               str(eval_count[0].rule_version))

        res_count = (await session.execute(
            select(IndicatorResult).where(IndicatorResult.evaluation_id == eval_id)
        )).scalars().all()
        ok("IndicatorResult = 34 条", len(res_count) == 34, f"实际 {len(res_count)}")

        # 主观修正审计字段默认 0
        all_zero_adjust = all(
            float(r.subjective_adjust or 0) == 0 for r in res_count
        )
        ok("主观修正默认 0", all_zero_adjust)

        recomputed = await _recompute_total(session, eval_id)
        ok(
            "total_score 可由 34 条结果重算",
            abs(recomputed - float(total_score)) <= 0.02,
            f"库重算 {recomputed} vs 接口 {total_score}",
        )

        # ── B. 失败场景 1：无分析 ─────────────────────────────────────
        task_b = SupervisionTask(
            task_no=f"TSK-SMOKE-{ts}-B",
            subject_name="测试主体（无分析）",
            task_type="black",
            status="pending",
            created_by="smoke_test",
        )
        session.add(task_b)
        await session.flush()
        created_tasks.append(task_b.id)

        r_b = await evaluate_task(session, task_b.id, "smoke_test")
        ok("无分析 → 返回 no_analysis", r_b.get("status") == "no_analysis",
           f"{r_b.get('status')}: {r_b.get('error')}")
        eval_b = (await session.execute(
            select(ComplianceEvaluation).where(ComplianceEvaluation.task_id == task_b.id)
        )).scalars().all()
        ok("无分析 → 不产生评价", len(eval_b) == 0, f"实际 {len(eval_b)}")
        res_b = (await session.execute(
            select(IndicatorResult).where(
                IndicatorResult.evaluation_id.in_(
                    select(ComplianceEvaluation.evaluation_id).where(
                        ComplianceEvaluation.task_id == task_b.id
                    )
                )
            )
        )).scalars().all()
        ok("无分析 → 不产生默认分", len(res_b) == 0, f"实际 {len(res_b)}")

        # ── C. 失败场景 2：有分析但无证据包 ───────────────────────────
        task_c = SupervisionTask(
            task_no=f"TSK-SMOKE-{ts}-C",
            subject_name="测试主体（快照缺失）",
            task_type="black",
            status="running",
            created_by="smoke_test",
        )
        session.add(task_c)
        await session.flush()
        created_tasks.append(task_c.id)

        analysis_c = GovernanceAnalysis(
            analysis_id=f"gov_smoke_{ts}_C",
            username="smoke_test",
            source="supervision_task",
            current_stage="subgraph",
            status="running",
            task_id=task_c.id,
        )
        session.add(analysis_c)
        await session.flush()
        created_analyses.append(analysis_c.analysis_id)

        r_c = await evaluate_task(session, task_c.id, "smoke_test")
        ok("快照缺失 → 返回 stale", r_c.get("status") == "stale",
           f"{r_c.get('status')}: {r_c.get('error')}")
        eval_c = (await session.execute(
            select(ComplianceEvaluation).where(ComplianceEvaluation.task_id == task_c.id)
        )).scalars().all()
        ok("快照缺失 → 不产生评价", len(eval_c) == 0, f"实际 {len(eval_c)}")

        # ── 清理测试数据 ─────────────────────────────────────────────
        for a in created_analyses:
            await session.execute(
                delete(IndicatorResult).where(
                    IndicatorResult.evaluation_id.in_(
                        select(ComplianceEvaluation.evaluation_id).where(
                            ComplianceEvaluation.analysis_id == a
                        )
                    )
                )
            )
            await session.execute(
                delete(ComplianceEvaluation).where(ComplianceEvaluation.analysis_id == a)
            )
        for t in created_tasks:
            await session.execute(
                delete(ComplianceEvaluation).where(ComplianceEvaluation.task_id == t)
            )
            await session.execute(delete(SupervisionTask).where(SupervisionTask.id == t))
        for a in created_analyses:
            await session.execute(
                delete(GovernanceAnalysis).where(GovernanceAnalysis.analysis_id == a)
            )
        await session.commit()
        print("  [INFO] 测试数据已清理")

    print("=" * 70)
    print(f"结果：{total - len(failures)} 通过 / {len(failures)} 失败")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
