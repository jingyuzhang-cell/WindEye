"""联合抽样（P5-4）：黑名单分级比例 + 白名单 PPS → 当前监管样本库（覆盖刷新）。"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import (
    Blacklist,
    CurrentSampleLibrary,
    SamplingBatch,
    Whitelist,
)
from modules.governance.sampling.services import blacklist_sampling, sampler_utils, whitelist_sampling


async def compute_mixed_candidates(
    session: AsyncSession,
    black_level_ratio: dict[int, float] | None,
    white_ratio: float,
    white_min_coverage: float,
    seed: int | None,
) -> dict[str, Any]:
    """计算联合抽样候选（dry-run）：只读名单数据，不写任何表。

    :return: {black_selected, white_selected, quotas, now}
    """
    black_rows = (await session.execute(
        select(Blacklist).where(Blacklist.status == 1)
    )).scalars().all()
    white_rows = (await session.execute(
        select(Whitelist).where(Whitelist.status == 1)
    )).scalars().all()

    # 空黑名单比例（{}）= 本次不抽黑名单（白名单单独抽样场景）；
    # None = 使用默认分级比例（旧 /mixed 端点兼容）。
    if not black_level_ratio:
        black_selected, quotas = [], {}
    else:
        black_selected, quotas = blacklist_sampling.sample_blacklist(
            black_rows, black_level_ratio, seed
        )
    now = datetime.utcnow() + timedelta(hours=8)  # 北京时间（UTC+8）
    white_selected, _weights = whitelist_sampling.sample_whitelist(
        white_rows, white_ratio, seed, white_min_coverage, now=now,
    )
    return {
        "black_selected": black_selected,
        "white_selected": white_selected,
        "quotas": quotas,
        "now": now,
    }


def _serialize_candidates(
    black_selected: list[dict[str, Any]],
    white_selected: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """候选 → 前端确认弹窗展示行（含来源标识）。"""
    results: list[dict[str, Any]] = []
    for item in black_selected:
        results.append({
            "subject_name": item["subject_name"],
            "subject_id": item.get("subject_id"),
            "subject_type": item.get("subject_type"),
            "source_type": "black",
            "risk_level": item.get("risk_level"),
            "weight": None,
            "sample_reason": item.get("selected_reason"),
        })
    for item in white_selected:
        results.append({
            "subject_name": item["subject_name"],
            "subject_id": item.get("subject_id"),
            "subject_type": item.get("subject_type"),
            "source_type": "white",
            "risk_level": None,
            "weight": item.get("weight"),
            "sample_reason": item.get("selected_reason"),
        })
    return results


async def apply_confirmed_samples(
    session: AsyncSession,
    black_selected: list[dict[str, Any]],
    white_selected: list[dict[str, Any]],
    quotas: dict[int, int],
    white_ratio: float,
    white_min_coverage: float,
    seed: int | None,
    now: datetime,
    username: str | None = None,
) -> dict[str, Any]:
    """确认后的候选写入样本库（覆盖刷新）＋白名单抽查回流＋批次记录。

    调用方需先 commit（本函数只 flush，不提交），保持与审计同事务。
    """
    # 回流：更新被抽中白名单主体的抽查次数 / 最近检查时间
    picked_names = {i["subject_name"] for i in white_selected}
    if picked_names:
        picked_rows = (await session.execute(
            select(Whitelist).where(Whitelist.subject_name.in_(picked_names))
        )).scalars().all()
        for row in picked_rows:
            row.sampled_times = (row.sampled_times or 0) + 1
            row.last_checked_at = now

    # 覆盖刷新：按来源分区覆盖（黑/白名单页可独立抽样确认，不互相清空）。
    # 仅当该分区有确认样本时才覆盖；空列表=该分区本次不参与，保留原分区数据。
    if black_selected:
        await overwrite_library_partition(session, "black", [
            {
                "subject_name": item["subject_name"],
                "subject_type": item.get("subject_type"),
                "risk_level": item.get("risk_level"),
                "weight": None,
                "selected_reason": item.get("selected_reason"),
            }
            for item in black_selected
        ], now)
    if white_selected:
        await overwrite_library_partition(session, "white", [
            {
                "subject_name": item["subject_name"],
                "subject_type": item.get("subject_type"),
                "risk_level": None,
                "weight": item.get("weight"),
                "selected_reason": item.get("selected_reason"),
            }
            for item in white_selected
        ], now)
    results = _serialize_candidates(black_selected, white_selected)

    params_snapshot = {
        "blacklist": {"level_ratio": quotas, "seed": seed},
        "whitelist": {"ratio": white_ratio, "min_coverage_ratio": white_min_coverage, "seed": seed},
    }
    batch = SamplingBatch(
        batch_no=sampler_utils.generate_batch_no("mixed"),
        sample_type="mixed",
        sample_method="level_ratio+pps",
        params=params_snapshot,
        sample_count=len(results),
        status="success",
        created_by=username,
    )
    session.add(batch)
    await session.flush()
    return {
        "success": True,
        "black_count": len(black_selected),
        "white_count": len(white_selected),
        "total": len(results),
        "sample_time": now.strftime("%Y-%m-%d %H:%M:%S"),
        "batch_no": batch.batch_no,
        "results": results,
    }


async def sample_mixed(
    session: AsyncSession,
    black_level_ratio: dict[int, float] | None,
    white_ratio: float,
    white_min_coverage: float,
    seed: int | None,
    username: str | None = None,
) -> dict[str, Any]:
    """一次联合抽样：黑名单分级比例 + 白名单 PPS，合并覆盖写入当前样本库。

    :return: {success, black_count, white_count, total, sample_time, results, batch_no}
    """
    candidates = await compute_mixed_candidates(
        session, black_level_ratio, white_ratio, white_min_coverage, seed,
    )
    result = await apply_confirmed_samples(
        session,
        black_selected=candidates["black_selected"],
        white_selected=candidates["white_selected"],
        quotas=candidates["quotas"],
        white_ratio=white_ratio,
        white_min_coverage=white_min_coverage,
        seed=seed,
        now=candidates["now"],
        username=username,
    )
    await session.commit()
    return result


async def overwrite_library_partition(
    session: AsyncSession,
    source_type: str,
    items: list[dict[str, Any]],
    now: datetime,
) -> int:
    """覆盖刷新 current_sample_library 中指定 source_type 分区（调用方同一事务）。

    - 删除该分区的旧记录后写入新结果；
    - 按 subject_name 去重（防止同一主体重复入样本库）；
    - 不 commit，由调用方统一提交（与批次/结果/回流同事务）。
    """
    await session.execute(
        delete(CurrentSampleLibrary).where(CurrentSampleLibrary.source_type == source_type)
    )
    seen: set[str] = set()
    inserted = 0
    for item in items:
        name = (item.get("subject_name") or "").strip()
        if not name or name in seen:
            continue
        seen.add(name)
        session.add(CurrentSampleLibrary(
            subject_name=name,
            subject_type=item.get("subject_type"),
            source_type=source_type,
            risk_level=item.get("risk_level"),
            weight=item.get("weight"),
            sample_reason=item.get("selected_reason"),
            sample_time=now,
        ))
        inserted += 1
    await session.flush()
    return inserted


async def get_sample_library(
    session: AsyncSession,
    page: int = 1,
    page_size: int = 20,
    source_type: str | None = None,
    keyword: str | None = None,
    sort_by: str | None = None,
    sort_order: str = "desc",
) -> dict[str, Any]:
    """当前样本库列表 + 统计（支持 risk_level / sample_time 排序）。"""
    from sqlalchemy import case, func

    base = select(CurrentSampleLibrary)
    if source_type:
        base = base.where(CurrentSampleLibrary.source_type == source_type)
    if keyword:
        base = base.where(CurrentSampleLibrary.subject_name.like(f"%{keyword}%"))

    total = (await session.execute(
        select(func.count()).select_from(base.order_by(None).subquery())
    )).scalar() or 0
    sortable = {
        "risk_level": CurrentSampleLibrary.risk_level,
        "sample_time": CurrentSampleLibrary.sample_time,
    }
    sort_col = sortable.get(sort_by or "")
    if sort_col is not None:
        # MySQL 不支持 NULLS LAST，用 CASE 标志列实现空值排最后
        null_flag = case((sort_col.is_(None), 1), else_=0)
        if sort_order == "desc":
            order_by = (null_flag.asc(), sort_col.desc(), CurrentSampleLibrary.id.desc())
        else:
            order_by = (null_flag.asc(), sort_col.asc(), CurrentSampleLibrary.id.desc())
    else:
        order_by = (CurrentSampleLibrary.id.desc(),)
    rows = (await session.execute(
        base.order_by(*order_by)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )).scalars().all()

    black_count = (await session.execute(
        select(func.count()).where(CurrentSampleLibrary.source_type == "black")
    )).scalar() or 0
    white_count = (await session.execute(
        select(func.count()).where(CurrentSampleLibrary.source_type == "white")
    )).scalar() or 0
    latest = (await session.execute(
        select(func.max(CurrentSampleLibrary.sample_time))
    )).scalar()
    # 黑/白分区各自最近更新时间（两边可能不同时抽样）
    black_latest = (await session.execute(
        select(func.max(CurrentSampleLibrary.sample_time))
        .where(CurrentSampleLibrary.source_type == "black")
    )).scalar()
    white_latest = (await session.execute(
        select(func.max(CurrentSampleLibrary.sample_time))
        .where(CurrentSampleLibrary.source_type == "white")
    )).scalar()

    def _ser(row: CurrentSampleLibrary) -> dict[str, Any]:
        return {
            "id": row.id,
            "subject_name": row.subject_name,
            "subject_type": row.subject_type,
            "source_type": row.source_type,
            "risk_level": row.risk_level,
            "weight": float(row.weight) if row.weight is not None else None,
            "sample_reason": row.sample_reason,
            "sample_time": row.sample_time.strftime("%Y-%m-%d %H:%M:%S") if row.sample_time else None,
        }

    return {
        "total": total,
        "data": [_ser(r) for r in rows],
        "stats": {
            "black_count": black_count,
            "white_count": white_count,
            "sample_time": latest.strftime("%Y-%m-%d %H:%M:%S") if latest else None,
            "black_sample_time": black_latest.strftime("%Y-%m-%d %H:%M:%S") if black_latest else None,
            "white_sample_time": white_latest.strftime("%Y-%m-%d %H:%M:%S") if white_latest else None,
        },
    }
