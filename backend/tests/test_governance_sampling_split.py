"""监管名单抽样职责拆分改造的自动化测试。

覆盖：
  1. 后端参数校验（比例 0~1、风险等级键 1~5、种子必须整数）
  2. 同类型抽样并发锁（进程内互斥、超时返回 False、释放后可再获取）
  3. 抽样缓存键的版本化隔离（bump 后旧键不命中）
"""

from __future__ import annotations

import asyncio

import pytest
from pydantic import ValidationError

from modules.governance.sampling import schemas
from modules.governance.sampling.services.sampling_lock import SamplingLock


# ── 参数校验 ──────────────────────────────────────────────────────────

def test_blacklist_ratio_out_of_range_rejected():
    with pytest.raises(ValidationError):
        schemas.BlacklistSamplingRequest(level_ratio={1: 1.5})
    with pytest.raises(ValidationError):
        schemas.BlacklistSamplingRequest(level_ratio={5: -0.1})


def test_blacklist_bad_level_key_rejected():
    with pytest.raises(ValidationError):
        schemas.BlacklistSamplingRequest(level_ratio={6: 0.5})


def test_blacklist_ratio_in_range_accepted():
    req = schemas.BlacklistSamplingRequest(level_ratio={1: 0.2, 2: 0.4, 5: 1.0})
    assert req.level_ratio == {1: 0.2, 2: 0.4, 5: 1.0}


def test_seed_must_be_integer():
    with pytest.raises(ValidationError):
        schemas.BlacklistSamplingRequest(seed=1.5)
    with pytest.raises(ValidationError):
        schemas.WhitelistSamplingRequest(seed="42")


def test_whitelist_ratio_range():
    with pytest.raises(ValidationError):
        schemas.WhitelistSamplingRequest(ratio=1.2)
    assert schemas.WhitelistSamplingRequest(ratio=0.1, seed=42).seed == 42


# ── 同类型抽样并发锁 ──────────────────────────────────────────────────

def test_sampling_lock_serializes_same_type():
    async def scenario():
        lock1 = SamplingLock("black")
        lock2 = SamplingLock("black")  # 同一类型第二把锁（模拟并发第二个请求）

        assert await lock1.acquire(timeout_seconds=0.5)
        # 第一个持锁期间，第二个获取应超时失败
        assert not await lock2.acquire(timeout_seconds=0.3)
        lock1.release()
        # 释放后第二个可以获取
        assert await lock2.acquire(timeout_seconds=0.5)
        lock2.release()

    asyncio.run(scenario())


def test_sampling_lock_types_are_independent():
    async def scenario():
        black = SamplingLock("black")
        white = SamplingLock("white")
        assert await black.acquire(timeout_seconds=0.5)
        # 不同类型不互斥（黑白可并发）
        assert await white.acquire(timeout_seconds=0.5)
        black.release()
        white.release()

    asyncio.run(scenario())


def test_sampling_lock_release_without_acquire_is_safe():
    lock = SamplingLock("black")
    lock.release()  # 不应抛异常


# ── 缓存键版本化 ──────────────────────────────────────────────────────

def test_sampling_cache_key_versioning(monkeypatch):
    from services.governance_cache_service import (
        get_data_version,
        gov_fingerprint,
        gov_get,
        gov_key,
        gov_set,
        bump_data_version,
    )

    import services.governance_cache_service as mod

    monkeypatch.setattr(mod, "REDIS_ENABLED", False)
    with mod._mem_lock:
        mod._mem_cache.clear()

    dv1 = get_data_version("sampling")
    key_v1 = gov_key(
        "sampling:library", "global",
        data_version=dv1,
        request_hash=gov_fingerprint({"page": 1, "pageSize": 20}),
    )
    gov_set(key_v1, {"total": 1}, ttl=7200)
    assert gov_get(key_v1) == {"total": 1}

    dv2 = bump_data_version("sampling")
    key_v2 = gov_key(
        "sampling:library", "global",
        data_version=dv2,
        request_hash=gov_fingerprint({"page": 1, "pageSize": 20}),
    )
    # 新版本键 miss（抽样后旧缓存不能命中）
    assert gov_get(key_v2) is None
    assert dv2 > dv1
