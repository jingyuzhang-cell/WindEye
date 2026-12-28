"""同类型抽样并发保护。

- 进程内：asyncio.Lock（单 worker 开发环境足够）
- Redis 可用：追加短时分布式锁（SET NX PX + Lua 释放），覆盖多 worker 场景
- 注意：Redis 关闭 + 多 worker 时只有进程内锁，不提供跨进程并发保护
"""

from __future__ import annotations

import asyncio
import logging
from uuid import uuid4

from core.redis_client import REDIS_ENABLED, get_redis

logger = logging.getLogger("governance.sampling.lock")

_LOCKS: dict[str, asyncio.Lock] = {}

_RELEASE_LUA = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then "
    "return redis.call('del', KEYS[1]) else return 0 end"
)


class SamplingLock:
    """按 sample_type（black/white）互斥的抽样锁。"""

    def __init__(self, sample_type: str) -> None:
        self.sample_type = sample_type
        self._local = _LOCKS.setdefault(sample_type, asyncio.Lock())
        self._redis_holder: tuple | None = None

    async def acquire(self, timeout_seconds: float = 10.0) -> bool:
        """获取锁；超时返回 False（调用方应回 409 提示稍后重试）。"""
        try:
            await asyncio.wait_for(self._local.acquire(), timeout=timeout_seconds)
        except (asyncio.TimeoutError, TimeoutError):
            return False

        if REDIS_ENABLED:
            redis = get_redis()
            if redis:
                token = uuid4().hex
                key = f"windeye:gov:lock:sampling:{self.sample_type}"
                try:
                    ok = redis.set(key, token, nx=True, px=int(timeout_seconds * 1000) + 5000)
                except Exception as exc:  # noqa: BLE001
                    logger.debug("sampling redis lock SET failed: %s", exc)
                    ok = True  # Redis 异常时降级为仅进程内锁
                if not ok:
                    self._local.release()
                    return False
                self._redis_holder = (redis, key, token)
        return True

    def release(self) -> None:
        if self._redis_holder is not None:
            redis, key, token = self._redis_holder
            self._redis_holder = None
            try:
                redis.eval(_RELEASE_LUA, 1, key, token)
            except Exception:  # noqa: BLE001
                pass
        try:
            self._local.release()
        except RuntimeError:  # 未持有锁时释放
            pass


def get_sampling_lock(sample_type: str) -> SamplingLock:
    """获取指定名单类型的抽样锁（black / white）。"""
    return SamplingLock(sample_type)
