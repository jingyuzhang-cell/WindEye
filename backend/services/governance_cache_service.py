"""治理流程统一缓存服务（v2）：Redis 优先 + 进程内 TTLCache 降级。

职责边界（缓存不是真实数据源，只缓存“可重算”的结果；Neo4j/MySQL/对象存储才是事实源）：
- 统一 API：gov_get / gov_set / gov_delete / gov_delete_prefix / gov_get_or_compute
- 版本化 Key：windeye:gov:v1:{namespace}:{workspace}:{entity}:dv{data_version}:{request_hash}
- TTL 分层：识别 6h、子图/群体/传导 2h、报告 24h、任务状态 2h/24h
- 并发击穿保护：进程内 per-key 锁（可选 Redis 锁留作多实例扩展）
- 大小保护：序列化 > 5MB 的结果不整体入缓存（只记元信息）
- 可观测：cache_hit / cache_miss / cache_error / compute_duration 等指标
- 数据版本 data_version：失效主路径（旧键不再访问，由 TTL 自然回收）
- 业务代码只调用本服务，永远不判断 Redis 是否存在

环境变量：
  REDIS_ENABLED / REDIS_URL（或 REDIS_HOST/REDIS_PORT/REDIS_PASSWORD/REDIS_DB）
  GOVERNANCE_CACHE_ENABLED=true
  GOVERNANCE_CACHE_DEFAULT_TTL=3600
  GOVERNANCE_CACHE_MAX_BYTES=5242880
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from typing import Any, Callable

from core.redis_client import (
    REDIS_ENABLED,
    cache_delete,
    cache_get_json,
    cache_set_json,
    get_redis,
)

logger = logging.getLogger("services.governance_cache")

CACHE_VERSION = "v1"
CACHE_PREFIX = f"windeye:gov:{CACHE_VERSION}:"
DATA_VERSION_PREFIX = "windeye:gov:dataversion:"

GOV_CACHE_ENABLED = os.getenv("GOVERNANCE_CACHE_ENABLED", "true").lower() == "true"
DEFAULT_TTL = int(os.getenv("GOVERNANCE_CACHE_DEFAULT_TTL", "3600"))
MAX_CACHE_BYTES = int(os.getenv("GOVERNANCE_CACHE_MAX_BYTES", str(5 * 1024 * 1024)))

# TTL 分层（按业务数据变化频率；data_version 负责正确性，TTL 只负责回收空间）
TTL: dict[str, int] = {
    "identify": 6 * 3600,
    "subgraph": 2 * 3600,
    "community": 2 * 3600,
    "transmission": 2 * 3600,
    "report": 24 * 3600,
    "task_running": 2 * 3600,
    "task_completed": 24 * 3600,
    "default": DEFAULT_TTL,
}

# ── 进程内降级缓存（带 TTL 与上限）────────────────────────────────────

_mem_lock = threading.RLock()
_mem_cache: dict[str, tuple[float, Any]] = {}
_mem_max_entries = 512

# per-key 并发锁（防缓存击穿）
_key_locks: dict[str, threading.Lock] = {}
_key_locks_guard = threading.Lock()


def _key_lock(key: str) -> threading.Lock:
    with _key_locks_guard:
        lock = _key_locks.get(key)
        if lock is None:
            lock = threading.Lock()
            _key_locks[key] = lock
        return lock


def _mem_get(key: str) -> Any:
    with _mem_lock:
        item = _mem_cache.get(key)
        if item is None:
            return None
        expires_at, value = item
        if expires_at and time.time() > expires_at:
            _mem_cache.pop(key, None)
            return None
        return value


def _mem_set(key: str, value: Any, ttl: int) -> None:
    with _mem_lock:
        _mem_cache[key] = (time.time() + ttl if ttl else 0, value)
        if len(_mem_cache) > _mem_max_entries:
            expired = [k for k, (e, _) in _mem_cache.items() if e and e < time.time()]
            for k in expired:
                _mem_cache.pop(k, None)
            if len(_mem_cache) > _mem_max_entries:
                oldest = sorted(_mem_cache.items(), key=lambda kv: kv[1][0])[:64]
                for k, _ in oldest:
                    _mem_cache.pop(k, None)


def _mem_delete_prefix(prefix: str) -> int:
    with _mem_lock:
        stale = [k for k in _mem_cache if k.startswith(prefix)]
        for k in stale:
            _mem_cache.pop(k, None)
        return len(stale)


# ── 可观测指标（进程内累计，供管理后台展示）────────────────────────────

_stats_lock = threading.Lock()
_stats: dict[str, float] = {}


def _bump_stat(name: str, amount: float = 1.0) -> None:
    with _stats_lock:
        _stats[name] = _stats.get(name, 0.0) + amount


def gov_cache_stats() -> dict[str, Any]:
    """返回当前进程的缓存指标。"""
    with _stats_lock:
        snapshot = dict(_stats)
    with _mem_lock:
        snapshot["mem_entries"] = len(_mem_cache)
    total = snapshot.get("cache_hit", 0) + snapshot.get("cache_miss", 0)
    snapshot["hit_ratio"] = round(snapshot.get("cache_hit", 0) / total, 4) if total else 0.0
    snapshot["redis_enabled"] = REDIS_ENABLED
    snapshot["governance_cache_enabled"] = GOV_CACHE_ENABLED
    return snapshot


# ── Key 构建 ──────────────────────────────────────────────────────────


def gov_key(
    namespace: str,
    workspace: str = "global",
    entity: str = "",
    data_version: int = 0,
    request_hash: str = "",
) -> str:
    """构造版本化缓存键（不含前缀）。

    windeye:gov:v1:{namespace}:{workspace}:{entity}:dv{data_version}:{request_hash}
    """
    parts = [namespace, workspace or "global"]
    if entity:
        parts.append(str(entity))
    if data_version:
        parts.append(f"dv{data_version}")
    if request_hash:
        parts.append(request_hash)
    return ":".join(parts)


def gov_fingerprint(payload: Any) -> str:
    """请求指纹：参数相同则命中缓存。"""
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]


# ── 统一 API ──────────────────────────────────────────────────────────


def _full_key(key: str) -> str:
    return f"{CACHE_PREFIX}{key}"


def gov_get(key: str) -> Any:
    """读取缓存。未命中返回 None。"""
    full_key = _full_key(key)
    if REDIS_ENABLED:
        try:
            value = cache_get_json(full_key)
            if value is not None:
                _bump_stat("cache_hit")
                return value
        except Exception as exc:  # noqa: BLE001
            _bump_stat("cache_error")
            logger.debug("gov cache Redis GET failed: %s", exc)
    value = _mem_get(full_key)
    if value is not None:
        _bump_stat("cache_hit")
        _bump_stat("cache_hit_mem")
        return value
    _bump_stat("cache_miss")
    return None


def gov_set(key: str, value: Any, ttl: int | None = None, max_bytes: int | None = None) -> bool:
    """写入缓存。大结果自动跳过（只记元信息），返回是否完整缓存。

    max_bytes：本键的大小上限（默认 MAX_CACHE_BYTES）；分析产物等大数据可单独放大。
    """
    if not GOV_CACHE_ENABLED:
        return False
    ttl = ttl if ttl is not None else TTL["default"]
    full_key = _full_key(key)
    size_limit = max_bytes if max_bytes is not None else MAX_CACHE_BYTES

    try:
        raw = json.dumps(value, ensure_ascii=False, default=str)
    except Exception:  # noqa: BLE001
        _bump_stat("cache_error")
        return False

    if len(raw.encode("utf-8")) > size_limit:
        _bump_stat("cache_overflow")
        meta = {
            "overflow": True,
            "storage": "skipped",
            "sizeBytes": len(raw.encode("utf-8")),
            "nodeCount": (
                len(value.get("nodes", []))
                if isinstance(value, dict) and isinstance(value.get("nodes"), list)
                else None
            ),
        }
        _mem_set(full_key, meta, ttl)
        return False

    if REDIS_ENABLED:
        try:
            cache_set_json(full_key, value, ttl)
        except Exception as exc:  # noqa: BLE001
            _bump_stat("cache_error")
            logger.debug("gov cache Redis SET failed: %s", exc)
    _mem_set(full_key, value, ttl)
    return True


def gov_delete(key: str) -> bool:
    """删除单个缓存键。"""
    full_key = _full_key(key)
    ok = False
    if REDIS_ENABLED:
        try:
            ok = bool(cache_delete(full_key))
        except Exception:  # noqa: BLE001
            ok = False
    with _mem_lock:
        _mem_cache.pop(full_key, None)
    return ok


def gov_delete_prefix(key_prefix: str) -> int:
    """按前缀失效（Redis SCAN + 内存遍历）。返回删除数量。

    注意：主失效路径应使用 data_version 递增（旧键不再被访问、由 TTL 回收），
    本函数仅用于紧急清理，避免依赖大批 SCAN+DEL。
    """
    full_prefix = f"{CACHE_PREFIX}{key_prefix}"
    removed = 0
    if REDIS_ENABLED:
        r = get_redis()
        if r:
            try:
                cursor = 0
                while True:
                    cursor, keys = r.scan(cursor=cursor, match=f"{full_prefix}*", count=200)
                    if keys:
                        r.delete(*keys)
                        removed += len(keys)
                    if cursor == 0:
                        break
            except Exception as exc:  # noqa: BLE001
                logger.debug("gov cache Redis SCAN failed: %s", exc)
    removed += _mem_delete_prefix(full_prefix)
    return removed


def gov_get_or_compute(
    key: str,
    compute: Callable[[], Any],
    ttl: int | None = None,
    force: bool = False,
    lock_seconds: int = 30,
) -> Any:
    """读取缓存，未命中时持锁计算一次（防缓存击穿），写回后返回。

    - force=True 时跳过读取直接重算；
    - 同一 key 并发进入时只有一个线程真正执行 compute，其余等待缓存形成；
    """
    if not force:
        cached = gov_get(key)
        if cached is not None:
            return cached

    lock = _key_lock(key)
    acquired = lock.acquire(timeout=lock_seconds)
    if not acquired:
        # 等不到本地锁：短暂等待后重读缓存
        time.sleep(0.3)
        value = gov_get(key)
        if value is not None:
            return value
        logger.warning("gov cache lock timeout for %s, computing anyway", key)

    try:
        if not force:
            cached = gov_get(key)
            if cached is not None:
                return cached
        t0 = time.monotonic()
        value = compute()
        _bump_stat("compute_duration", time.monotonic() - t0)
        _bump_stat("compute_count")
        gov_set(key, value, ttl)
        return value
    finally:
        if acquired:
            lock.release()
        with _key_locks_guard:
            _key_locks.pop(key, None)


# ── 数据版本（data_version）：缓存失效的主路径 ────────────────────────


def _dv_key(source: str) -> str:
    return f"{DATA_VERSION_PREFIX}{source}"


def get_data_version(source: str) -> int:
    """读取数据源版本号（未初始化返回 1）。"""
    if REDIS_ENABLED:
        r = get_redis()
        if r:
            try:
                raw = r.get(_dv_key(source))
                return int(raw) if raw else 1
            except Exception as exc:  # noqa: BLE001
                logger.debug("dataversion Redis GET failed: %s", exc)
    with _mem_lock:
        item = _mem_cache.get(_dv_key(source))
        return int(item[1]) if item else 1


def bump_data_version(source: str) -> int:
    """数据源版本号 +1（上传 / 删除 / 重新解析时调用）。

    旧版本缓存键不再被访问，由 TTL 自然回收，避免大批 SCAN+DEL。
    """
    new_version = 0
    if REDIS_ENABLED:
        r = get_redis()
        if r:
            try:
                new_version = int(r.incr(_dv_key(source)))
            except Exception as exc:  # noqa: BLE001
                logger.debug("dataversion Redis INCR failed: %s", exc)
    with _mem_lock:
        if not new_version:
            # 版本号从 1 起：未初始化视为当前版本 1，bump 后为 2
            item = _mem_cache.get(_dv_key(source))
            cur = int(item[1]) if item else 1
            new_version = cur + 1
        _mem_cache[_dv_key(source)] = (0, new_version)
    logger.info("data_version bump: source=%s -> %s", source, new_version)
    return new_version


# ── 兼容别名（旧调用点过渡期使用）─────────────────────────────────────

gov_cache_get = gov_get
gov_cache_set = gov_set


def gov_cache_invalidate_prefix(prefix: str) -> int:
    """兼容别名：按前缀失效。"""
    return gov_delete_prefix(prefix)

