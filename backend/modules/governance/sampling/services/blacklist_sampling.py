"""黑名单分级比例抽样（Level Ratio Sampling）。

按风险等级分组，各级配额 quota_i = round(count_i × p_i)，组内随机抽取，
不设总样本量上限（每组最多不超过该组人数），固定种子可复现。
"""

from __future__ import annotations

from typing import Any

from db.models import Blacklist
from modules.governance.sampling.services import sampler_utils
from sqlalchemy.ext.asyncio import AsyncSession


def compute_quotas(
    grouped: dict[int, list[dict[str, Any]]],
    level_ratio: dict[int, float],
) -> dict[int, int]:
    """计算各级配额（配额 = 组内人数 × 该级比例，不超过组内人数）。"""
    ratio = sampler_utils.normalize_level_ratio(level_ratio)
    quotas: dict[int, int] = {}
    for level in range(1, 6):
        count = len(grouped.get(level, []))
        quota = int(count * ratio.get(level, 0.0) + 0.5)
        quotas[level] = min(quota, count)
    return quotas


def sample_blacklist(
    rows: list[Blacklist],
    level_ratio: dict[int, float] | None,
    seed: int | None,
) -> tuple[list[dict[str, Any]], dict[int, int]]:
    """执行分级比例抽样（不设总样本量上限）。

    :return: (选中行列表, 各级配额)
    """
    grouped: dict[int, list[Blacklist]] = {1: [], 2: [], 3: [], 4: [], 5: []}
    for row in rows:
        level = int(row.risk_level or 1)
        if level in grouped:
            grouped[level].append(row)

    quotas = compute_quotas(
        {k: [r.__dict__ for r in v] for k, v in grouped.items()},
        level_ratio,
    )

    selected: list[dict[str, Any]] = []
    for level in range(1, 6):
        pool = grouped.get(level, [])
        quota = quotas.get(level, 0)
        if quota <= 0 or not pool:
            continue
        # 组内随机（每级用独立种子流保证可复现）
        level_seed = seed if seed is None else seed + level * 7919
        rng_selected = sampler_utils.weighted_sample_without_replacement(
            [{"row": r, "_w": 1.0} for r in pool],
            [1.0] * len(pool),
            quota,
            level_seed,
        )
        for item in rng_selected:
            row: Blacklist = item["row"]
            selected.append(
                {
                    "subject_id": row.subject_id,
                    "subject_name": row.subject_name,
                    "subject_type": row.subject_type,
                    "risk_level": row.risk_level,
                    "weight": None,
                    "probability": None,
                    "selected_reason": f"分级比例抽样：{level}级配额{quota}",
                }
            )
    return selected, quotas
