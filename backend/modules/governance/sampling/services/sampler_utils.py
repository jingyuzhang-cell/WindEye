"""抽样工具函数：批次号生成、加权不放回抽样（可复现）。"""

from __future__ import annotations

import math
import random
from datetime import datetime
from typing import Any


def generate_batch_no(sample_type: str) -> str:
    """生成唯一批次号：BLK-... / WHT-... / MIX-...（联合抽样）"""
    prefix = "BLK" if sample_type == "black" else ("MIX" if sample_type == "mixed" else "WHT")
    ts = datetime.now().strftime("%Y%m%d%H%M%S")
    suffix = f"{random.SystemRandom().randint(100000, 999999)}"
    return f"{prefix}-{ts}-{suffix}"


def weighted_sample_without_replacement(
    items: list[dict[str, Any]],
    weights: list[float],
    k: int,
    seed: int | None = None,
) -> list[dict[str, Any]]:
    """带权不放回抽样（Efraimidis-Spirakis 算法），固定种子可复现。

    key = uniform(0,1) ** (1 / w)，取 key 最大的前 k 个。
    """
    if k <= 0 or not items:
        return []
    if k >= len(items):
        return list(items)

    rng = random.Random(seed)
    keys: list[tuple[float, dict[str, Any]]] = []
    for item, w in zip(items, weights):
        safe_w = max(w, 1e-9)
        try:
            key = rng.random() ** (1.0 / safe_w)
        except (OverflowError, ZeroDivisionError):
            key = rng.random()
        keys.append((key, item))
    keys.sort(key=lambda x: x[0], reverse=True)
    return [item for _, item in keys[:k]]


def normalize_level_ratio(level_ratio: dict[int, float] | None) -> dict[int, float]:
    """整理等级比例（不归一化）：每级比例即该级组内的抽取百分比（0-1）。

    默认 Ⅰ20% Ⅱ40% Ⅲ60% Ⅳ80% Ⅴ100%；越界值裁剪到 [0, 1]。
    """
    default = {1: 0.20, 2: 0.40, 3: 0.60, 4: 0.80, 5: 1.00}
    if not level_ratio:
        return default
    result: dict[int, float] = {}
    for key, value in level_ratio.items():
        result[int(key)] = max(0.0, min(1.0, float(value)))
    if sum(result.values()) <= 0:
        return default
    return result


def round_quota(total: int, ratio: float) -> int:
    """配额取整（四舍五入，最小 1 或 0）。"""
    if ratio <= 0:
        return 0
    return max(1, int(round(total * ratio)))


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def safe_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
