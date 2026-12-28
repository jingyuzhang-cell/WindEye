"""治理统一缓存服务 v2 自动化测试（无需 Redis，走进程内降级路径验证语义）。

覆盖用户 15 点要求的核心行为：
  1. miss → compute 一次并写回
  2. hit → 不再 compute
  3. force → 强制重算
  4. Redis 关闭 → 内存降级不抛异常
  5. 数据版本 bump → 旧版本键不再命中（版本化失效）
  6. 多用户同 source 隔离（workspace 维度）
  7. 并发同一 key → 只 compute 一次（防击穿）
"""

from __future__ import annotations

import threading
import time

import pytest

from services.governance_cache_service import (
    TTL,
    bump_data_version,
    get_data_version,
    gov_cache_stats,
    gov_delete,
    gov_delete_prefix,
    gov_fingerprint,
    gov_get,
    gov_get_or_compute,
    gov_key,
    gov_set,
)


@pytest.fixture(autouse=True)
def _clean_cache(monkeypatch):
    """每个用例前关闭 Redis、清空内存缓存与指标。"""
    import services.governance_cache_service as mod

    monkeypatch.setattr(mod, "REDIS_ENABLED", False)
    with mod._mem_lock:
        mod._mem_cache.clear()
    with mod._stats_lock:
        mod._stats.clear()
    with mod._key_locks_guard:
        mod._key_locks.clear()
    yield


def test_miss_then_compute_and_write_back():
    calls = {"n": 0}

    def compute():
        calls["n"] += 1
        return {"value": 42}

    key = gov_key("identify", "user-a", "source-x", data_version=1)
    assert gov_get(key) is None
    result = gov_get_or_compute(key, compute, ttl=TTL["identify"])
    assert result == {"value": 42}
    assert calls["n"] == 1
    # 再次读取命中缓存，不重算
    assert gov_get_or_compute(key, compute, ttl=TTL["identify"]) == {"value": 42}
    assert calls["n"] == 1


def test_force_recompute():
    calls = {"n": 0}

    def compute():
        calls["n"] += 1
        return {"n": calls["n"]}

    key = gov_key("subgraph", "user-a", "evt-1", data_version=1)
    assert gov_get_or_compute(key, compute, ttl=TTL["subgraph"])["n"] == 1
    # 非 force：命中
    assert gov_get_or_compute(key, compute, ttl=TTL["subgraph"])["n"] == 1
    # force：重算
    assert gov_get_or_compute(key, compute, ttl=TTL["subgraph"], force=True)["n"] == 2


def test_versioned_key_invalidation_via_bump():
    """data_version 递增后，旧版本键不再命中（失效主路径，无需物理删除）。"""
    source = "uploaded_docs"
    v1 = get_data_version(source)
    key_v1 = gov_key("identify", "user-a", source, data_version=v1)
    gov_set(key_v1, {"stage": "v1"}, ttl=TTL["identify"])
    assert gov_get(key_v1) == {"stage": "v1"}

    v2 = bump_data_version(source)
    assert v2 == v1 + 1
    key_v2 = gov_key("identify", "user-a", source, data_version=v2)
    # 新版本键 miss（业务将重新计算），旧键虽然仍在但不再被访问
    assert gov_get(key_v2) is None
    assert v2 != v1


def test_workspace_isolation_between_users():
    """两个用户同一 source：键不同、互不命中。"""
    source = "uploaded_docs"
    dv = get_data_version(source)
    key_a = gov_key("identify", "user-a", source, data_version=dv)
    key_b = gov_key("identify", "user-b", source, data_version=dv)
    assert key_a != key_b
    gov_set(key_a, {"owner": "a"}, ttl=TTL["identify"])
    assert gov_get(key_a) == {"owner": "a"}
    assert gov_get(key_b) is None


def test_request_fingerprint_changes_key():
    """相同命名空间但不同请求参数 → 指纹不同 → 键不同。"""
    a = {"event": {"name": "处罚A"}, "entities": [{"name": "甲公司"}]}
    b = {"event": {"name": "处罚A"}, "entities": [{"name": "乙公司"}]}
    assert gov_fingerprint(a) != gov_fingerprint(b)
    key_a = gov_key("subgraph", "user-a", "evt", 1, request_hash=gov_fingerprint(a))
    key_b = gov_key("subgraph", "user-a", "evt", 1, request_hash=gov_fingerprint(b))
    assert key_a != key_b


def test_delete_and_delete_prefix():
    key1 = gov_key("report", "user-a", "r1", data_version=1)
    key2 = gov_key("report", "user-a", "r2", data_version=1)
    gov_set(key1, {"v": 1}, ttl=TTL["report"])
    gov_set(key2, {"v": 2}, ttl=TTL["report"])
    assert gov_delete(key1) in (True, False)
    assert gov_get(key1) is None
    assert gov_get(key2) == {"v": 2}
    removed = gov_delete_prefix(gov_key("report", "user-a"))
    assert removed >= 1
    assert gov_get(key2) is None


def test_concurrent_same_key_single_compute():
    """10 线程并发同一 key：只 compute 一次（锁内 double-check）。"""
    calls = {"n": 0}

    def compute():
        calls["n"] += 1
        time.sleep(0.05)
        return {"computed": True}

    key = gov_key("subgraph", "user-a", "evt-conc", data_version=1)
    results: list = []

    def worker():
        results.append(gov_get_or_compute(key, compute, ttl=TTL["subgraph"], lock_seconds=30))

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    assert calls["n"] == 1, f"expected single compute, got {calls['n']}"
    assert len(results) == 10
    assert all(r == {"computed": True} for r in results)


def test_cache_stats_counts():
    key = gov_key("identify", "user-a", "stats-src", data_version=1)
    gov_get(key)  # miss
    gov_set(key, {"v": 1}, ttl=TTL["identify"])
    gov_get(key)  # hit
    stats = gov_cache_stats()
    assert stats["cache_hit"] >= 1
    assert stats["cache_miss"] >= 1
    assert stats["redis_enabled"] is False
    assert stats["hit_ratio"] == pytest.approx(
        stats["cache_hit"] / (stats["cache_hit"] + stats["cache_miss"]),
        abs=0.01,
    )


def test_large_payload_skipped_with_meta():
    """超大结果不整体入缓存，仅记溢出元信息。"""
    big = {"nodes": [{"x": "y" * 1024} for _ in range(6000)]}  # ~6MB
    key = gov_key("subgraph", "user-a", "evt-big", data_version=1)
    ok = gov_set(key, big, ttl=TTL["subgraph"])
    assert ok is False
    cached = gov_get(key)
    assert isinstance(cached, dict) and cached.get("overflow") is True
    assert cached.get("storage") == "skipped"
