"""黑名单批量幂等写入（Phase 4b）：identity_key + ON DUPLICATE KEY UPDATE。

- identity_key = inner_code 或 "NAME:" + 规范化主体名（唯一索引保证数据库级幂等）；
- 重跑同一 analysis：行数不增加，只更新风险字段与溯源字段；
- 更新字段：risk_level/risk_score/analysis_id/event_id/community_score/
  transmission_score/reason/evidence_summary/source_attributes/algorithm_version/updated_at。
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from modules.governance.identity_key import build_identity_key

logger = logging.getLogger("services.governance_blacklist")

# 幂等键冲突时更新的字段（不含 identity_key/subject_name）
UPSERT_UPDATE_FIELDS = [
    "risk_level", "risk_score", "analysis_id", "event_id",
    "community_score", "transmission_score",
    "reason", "evidence_summary", "source_attributes",
    "algorithm_version", "threshold_version", "source", "status",
]


async def upsert_blacklist_batch(
    session: AsyncSession,
    entries: list[dict[str, Any]],
    *,
    username: str | None = None,
) -> dict[str, Any]:
    """批量 UPSERT 黑名单（幂等）。

    entries 元素字段：
      subject_name（必填）、inner_code（可选）、subject_type、risk_level、
      risk_score、community_score、transmission_score、analysis_id、event_id、
      reason、evidence_summary、algorithm_version、threshold_version

    :return: {inserted, updated, skipped, total}
    """
    now = datetime.utcnow() + timedelta(hours=8)  # 北京时间
    inserted = 0
    updated = 0
    skipped = 0
    for entry in entries:
        subject_name = str(entry.get("subject_name") or "").strip()
        if not subject_name:
            skipped += 1
            continue
        inner_code = str(entry.get("inner_code") or "").strip() or None
        identity_key = build_identity_key(subject_name, inner_code)
        if not identity_key:
            skipped += 1
            continue

        # 来源属性快照：图谱节点属性 + 分析信号（供黑名单详情展示）
        attrs = entry.get("source_attributes")
        if isinstance(attrs, str):
            try:
                attrs = json.loads(attrs)
            except (TypeError, ValueError):
                attrs = {"raw": attrs}
        if not isinstance(attrs, dict):
            attrs = None
        # 原生 SQL 写入 JSON 列：需显式序列化（驱动无法直接适配 dict）
        attrs_json = json.dumps(attrs, ensure_ascii=False, default=str) if attrs else None

        values = {
            "subject_name": subject_name[:255],
            "subject_type": str(entry.get("subject_type") or "COMPANY")[:32],
            "subject_id": str(entry.get("subject_id") or "").strip()[:64] or None,
            "identity_key": identity_key,
            "inner_code": inner_code,
            "risk_level": int(entry.get("risk_level") or 1),
            "risk_score": entry.get("risk_score"),
            "source": "auto_analysis",
            "status": 1,
            "analysis_id": str(entry.get("analysis_id") or "")[:64] or None,
            "event_id": str(entry.get("event_id") or "")[:64] or None,
            "community_score": entry.get("community_score"),
            "transmission_score": entry.get("transmission_score"),
            "reason": str(entry.get("reason") or "")[:500] or None,
            "evidence_summary": str(entry.get("evidence_summary") or "")[:500] or None,
            "source_attributes": attrs_json,
            "algorithm_version": str(entry.get("algorithm_version") or "")[:32] or None,
            "threshold_version": str(entry.get("threshold_version") or "")[:32] or None,
            "created_by": username,
            "updated_by": username,
            "created_at": now,
            "updated_at": now,
        }
        update_sql = ", ".join(f"`{f}` = VALUES(`{f}`)" for f in UPSERT_UPDATE_FIELDS)
        statement = text(f"""
            INSERT INTO blacklist
            (`subject_name`, `subject_type`, `subject_id`, `identity_key`, `inner_code`,
             `risk_level`, `risk_score`, `source`, `status`,
             `analysis_id`, `event_id`, `community_score`, `transmission_score`,
             `reason`, `evidence_summary`, `source_attributes`,
             `algorithm_version`, `threshold_version`,
             `created_by`, `updated_by`, `created_at`, `updated_at`)
            VALUES
            (:subject_name, :subject_type, :subject_id, :identity_key, :inner_code,
             :risk_level, :risk_score, :source, :status,
             :analysis_id, :event_id, :community_score, :transmission_score,
             :reason, :evidence_summary, :source_attributes,
             :algorithm_version, :threshold_version,
             :created_by, :updated_by, :created_at, :updated_at)
            ON DUPLICATE KEY UPDATE
              `subject_id` = COALESCE(VALUES(`subject_id`), `subject_id`),
              {update_sql},
              `updated_by` = VALUES(`updated_by`),
              `updated_at` = VALUES(`updated_at`)
        """)
        try:
            await session.execute(statement, values)
            inserted += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning("[blacklist upsert] failed for %s: %s", subject_name, exc)
            skipped += 1
    await session.commit()
    logger.info(
        "[blacklist upsert] total=%d inserted=%d updated=%d skipped=%d",
        len(entries), inserted, updated, skipped,
    )
    return {"inserted": inserted, "updated": updated, "skipped": skipped, "total": len(entries)}
