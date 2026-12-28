"""白名单 PPS（Probability Proportional Sampling）比例抽样（动态均衡版）。

综合权重 = 0.6 * 原始权重 + 0.4 * 抽查补偿（0.5^sampled_times），
权重越高、长期未被抽查的主体入选概率越高；
近期（默认 2 天内）已被抽查的主体进入冷却期，本次不再抽取；
固定种子可复现。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from db.models import Whitelist
from modules.governance.sampling.services import sampler_utils

DEFAULT_COOL_DOWN_DAYS = 2


def final_weight(weight: float | None, sampled_times: int) -> float:
    """综合权重：原始权重 60% + 抽查补偿 40%（每被抽一次补偿减半）。"""
    w = sampler_utils.safe_float(weight, 0.5)
    w = sampler_utils.clamp(w, 0.0, 1.0)
    compensation = 0.5 ** max(sampled_times, 0)
    return sampler_utils.clamp(0.6 * w + 0.4 * compensation, 0.0, 1.0)


def beijing_now() -> datetime:
    """北京时间（UTC+8，naive 与库内 DateTime 对齐）。"""
    return datetime.utcnow() + timedelta(hours=8)


def sample_whitelist(
    rows: list[Whitelist],
    ratio: float,
    seed: int | None,
    min_coverage_ratio: float = 0.0,
    cool_down_days: int = DEFAULT_COOL_DOWN_DAYS,
    now: datetime | None = None,
) -> tuple[list[dict[str, Any]], list[float]]:
    """按比例 PPS 抽样（冷却期 + 均衡补偿）。

    - 冷却期：last_checked_at 距现在不足 cool_down_days 天的主体不参与本次抽样；
    - 均衡补偿：sampled_times 越少综合权重越高，未抽查过的优先入选；
    - 比例与保底覆盖率按「冷却后候选总数」计算。

    :return: (选中行列表（含入选概率）, 最终权重列表（与候选 rows 对齐）)
    """
    ratio = sampler_utils.clamp(ratio, 0.0, 1.0)
    now = now or beijing_now()
    cool_cutoff = now - timedelta(days=cool_down_days)

    eligible: list[Whitelist] = []
    cooled: list[Whitelist] = []
    for r in rows:
        last = r.last_checked_at
        if last is not None and last >= cool_cutoff:
            cooled.append(r)
        else:
            eligible.append(r)
    # 冷却期内主体过多导致候选不足时，按抽查次数升序放回（保障最低覆盖率）
    total = len(eligible)
    if total == 0 and rows:
        rows_sorted = sorted(rows, key=lambda r: r.sampled_times or 0)
        overflow = rows_sorted[: len(rows_sorted)]
        eligible = overflow
        total = len(eligible)

    weights = [final_weight(r.weight, r.sampled_times or 0) for r in eligible]

    # 最低随机覆盖率：保底抽样数
    # 注意：不使用 round()（银行家舍入会让 total=1、ratio=0.5 时得到 0）
    k = int(total * ratio + 0.5)
    min_k = int(total * sampler_utils.clamp(min_coverage_ratio, 0.0, 1.0) + 0.5)
    k = max(k, min_k)
    if total > 0 and (ratio > 0 or min_coverage_ratio > 0):
        k = max(k, 1)
    k = min(k, total)

    weight_sum = sum(weights) or 1.0
    picked = sampler_utils.weighted_sample_without_replacement(
        [{"row": r, "_w": w} for r, w in zip(eligible, weights)],
        weights,
        k,
        seed,
    )
    picked_rows = {id(item["row"]): item for item in picked}

    selected: list[dict[str, Any]] = []
    for row in eligible:
        item = picked_rows.get(id(row))
        if item is None:
            continue
        w = item["_w"]
        selected.append(
            {
                "subject_id": row.subject_id,
                "subject_name": row.subject_name,
                "subject_type": row.subject_type,
                "risk_level": None,
                "weight": round(w, 4),
                "probability": round(w / weight_sum, 6),
                "selected_reason": f"PPS 比例抽样：综合权重 {w:.4f}",
            }
        )
    return selected, weights
