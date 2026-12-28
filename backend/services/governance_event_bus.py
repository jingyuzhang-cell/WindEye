"""GovernanceEventBus — 编排事件总线（SSE 数据源）。

- Redis 可用：Redis Streams（短期事件历史 + 订阅），key ``windeye:gov:run:{runId}:events``，TTL 2h；
- Redis 不可用：进程内 per-run 队列（asyncio.Condition），单 worker 开发环境可用；
- 业务编排层只调用 publish / get_history / wait_event，不判断 Redis。

多 worker 边界：Redis 关闭 + 多 worker 时进程内队列不跨进程，生产多实例应开启 Redis。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any

from core.redis_client import REDIS_ENABLED, get_redis

logger = logging.getLogger("services.governance_event_bus")

RUN_STREAM_PREFIX = "windeye:gov:run:"
RUN_STREAM_TTL_SECONDS = 2 * 3600

# ── 进程内降级队列 ─────────────────────────────────────────────────────

_mem_events: dict[str, list[tuple[str, dict]]] = {}  # run_id -> [(seq, event)]
_mem_conds: dict[str, asyncio.Condition] = {}
_mem_lock = asyncio.Lock()


def _mem_cond(run_id: str) -> asyncio.Condition:
    cond = _mem_conds.get(run_id)
    if cond is None:
        cond = asyncio.Condition()
        _mem_conds[run_id] = cond
    return cond


def _mem_seq(run_id: str) -> int:
    return len(_mem_events.get(run_id, []))


def _stream_key(run_id: str) -> str:
    return f"{RUN_STREAM_PREFIX}{run_id}:events"


class GovernanceEventBus:
    """编排事件总线（单例使用）。"""

    async def publish(self, run_id: str, event: dict[str, Any]) -> None:
        """发布一条事件。event 至少含 event/runId/analysisId/stage/status/timestamp。"""
        event.setdefault("runId", run_id)
        event.setdefault("timestamp", time.strftime("%Y-%m-%d %H:%M:%S"))
        if REDIS_ENABLED:
            redis = get_redis()
            if redis:
                try:
                    stream_id = redis.xadd(
                        _stream_key(run_id),
                        {"payload": json.dumps(event, ensure_ascii=False, default=str)},
                        maxlen=2000,
                    )
                    redis.expire(_stream_key(run_id), RUN_STREAM_TTL_SECONDS)
                    logger.debug("event bus redis publish %s -> %s", run_id, stream_id)
                    return
                except Exception as exc:  # noqa: BLE001
                    logger.debug("event bus redis publish failed: %s", exc)
        # 进程内降级
        async with _mem_lock:
            seq = _mem_seq(run_id)
            _mem_events.setdefault(run_id, []).append((str(seq), event))
        cond = _mem_cond(run_id)
        async with cond:
            cond.notify_all()

    async def get_history(self, run_id: str) -> list[tuple[str, dict]]:
        """返回全部历史事件 [(seq, event), ...]，用于 SSE 重连时补齐。"""
        if REDIS_ENABLED:
            redis = get_redis()
            if redis:
                try:
                    entries = redis.xrange(_stream_key(run_id), min="-", max="+", count=500)
                    return [
                        (entry_id, json.loads(payload.get("payload", "{}")))
                        for entry_id, payload in entries
                        if isinstance(payload, dict)
                    ]
                except Exception as exc:  # noqa: BLE001
                    logger.debug("event bus redis history failed: %s", exc)
        async with _mem_lock:
            return list(_mem_events.get(run_id, []))

    async def wait_event(
        self,
        run_id: str,
        last_seq: str | None,
        timeout_seconds: float = 10.0,
    ) -> tuple[str, dict] | None:
        """等待 last_seq 之后的下一条事件；超时返回 None。"""
        if REDIS_ENABLED:
            redis = get_redis()
            if redis:
                try:
                    result = redis.xread(
                        {_stream_key(run_id): last_seq or "$"},
                        count=1,
                        block=int(timeout_seconds * 1000),
                    )
                    if result:
                        _key, entries = result[0]
                        if entries:
                            entry_id, payload = entries[0]
                            event = json.loads(
                                payload.get("payload", "{}") if isinstance(payload, dict) else "{}"
                            )
                            return entry_id, event
                    return None
                except Exception as exc:  # noqa: BLE001
                    logger.debug("event bus redis wait failed: %s", exc)
        # 进程内降级
        cond = _mem_cond(run_id)
        target = 0 if last_seq is None else int(last_seq) + 1
        async with cond:
            try:
                await asyncio.wait_for(
                    cond.wait_for(lambda: _mem_seq(run_id) > max(0, target - 1 if target else 0)),
                    timeout=timeout_seconds,
                )
            except (asyncio.TimeoutError, TimeoutError):
                return None
        async with _mem_lock:
            events = _mem_events.get(run_id, [])
            if target < len(events):
                return events[target]
        return None


event_bus = GovernanceEventBus()
