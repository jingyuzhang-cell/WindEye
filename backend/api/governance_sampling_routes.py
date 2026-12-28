"""两级抽样算法 API — Phase 3

- 黑名单：分级比例抽样（level_ratio）
- 白名单：PPS 比例抽样（weight + 抽查补偿）
- 批次/结果查询 + 审计接入（复用 write_operation_log）
- 未配置 MySQL 时使用内存 dev store 兜底
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from db import get_db, is_mysql_configured
from db.models import Base, Blacklist, SamplingBatch, SamplingResult, Whitelist
from modules.governance.sampling import schemas
from modules.governance.sampling.services import blacklist_sampling, sampler_utils, whitelist_sampling
from modules.governance.sampling.services.sampling_lock import get_sampling_lock
from services.audit_service import write_operation_log
from services.governance_cache_service import (
    TTL,
    bump_data_version,
    get_data_version,
    gov_fingerprint,
    gov_get,
    gov_key,
    gov_set,
)

router = APIRouter(prefix="/api/v1/governance/sampling", tags=["governance-sampling"])

# 抽样类读接口缓存 TTL（2 小时）；POST 抽样接口本身不缓存
SAMPLING_CACHE_TTL = 2 * 3600


def _sampling_data_version() -> int:
    """抽样数据版本：每次黑白名单抽样成功后 +1（读缓存失效的主路径）。"""
    return get_data_version("sampling")


def _bump_sampling_cache() -> None:
    """抽样提交成功后递增缓存版本（必须在 DB 提交成功之后调用）。"""
    try:
        bump_data_version("sampling")
    except Exception:  # noqa: BLE001
        pass


# ── dev 内存兜底 ──────────────────────────────────────────────────────

class _DevSamplingStore:
    def __init__(self) -> None:
        self.batches: dict[int, dict[str, Any]] = {}
        self.results: dict[int, list[dict[str, Any]]] = {}
        self._next_id = 1
        self._lock = threading.Lock()

    def create_batch(self, sample_type: str, method: str, params: dict, results: list[dict]) -> int:
        with self._lock:
            bid = self._next_id
            self._next_id += 1
            self.batches[bid] = {
                "id": bid,
                "batch_no": sampler_utils.generate_batch_no(sample_type),
                "sample_type": sample_type,
                "sample_method": method,
                "params": params,
                "sample_count": len(results),
                "status": "success",
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            self.results[bid] = results
            return bid


_dev_sampling_store = _DevSamplingStore()


def _use_dev_store() -> bool:
    return not is_mysql_configured()


# ── 表懒创建（幂等）────────────────────────────────────────────────────

_table_ready = False
_table_lock = threading.Lock()


async def _ensure_tables(session: AsyncSession) -> None:
    global _table_ready
    if _table_ready:
        return
    with _table_lock:
        if _table_ready:
            return
        async with session.bind.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        _table_ready = True


def _get_username(request: Request) -> str | None:
    return getattr(request.state, "username", None) or getattr(request.state, "user_id", None)


async def _audit(session: AsyncSession, request: Request, operation_type: str,
                 operation_name: str, resource_id: str | None = None,
                 after_data: dict | None = None) -> None:
    try:
        await write_operation_log(
            session,
            operation_type=operation_type,
            username=_get_username(request),
            operation_name=operation_name,
            resource_type="governance_sampling",
            resource_id=resource_id,
            request_method=request.method,
            request_path=request.url.path,
            ip_address=request.client.host if request.client else None,
            after_data=after_data,
        )
    except Exception:
        pass


# ── 黑名单分级比例抽样 ────────────────────────────────────────────────

@router.post("/blacklist")
async def sample_blacklist(request: Request, payload: schemas.BlacklistSamplingRequest):
    params_snapshot = {
        "level_ratio": payload.level_ratio or {1: 0.20, 2: 0.40, 3: 0.60, 4: 0.80, 5: 1.00},
        "seed": payload.seed,
    }

    if _use_dev_store():
        return {"success": False, "error": "MySQL 未配置，抽样能力不可用"}

    # 同类型并发保护：两个黑名单抽样不能同时覆盖样本库黑分区
    lock = get_sampling_lock("black")
    if not await lock.acquire(timeout_seconds=10.0):
        raise HTTPException(status_code=409, detail="已有黑名单抽样正在执行，请稍后再试")

    db = get_db()
    try:
        async with db._session_factory() as session:
            await _ensure_tables(session)
            rows = (await session.execute(
                select(Blacklist).where(Blacklist.status == 1)
            )).scalars().all()
            selected, quotas = blacklist_sampling.sample_blacklist(
                rows, payload.level_ratio, payload.seed,
            )

            batch = SamplingBatch(
                batch_no=sampler_utils.generate_batch_no("black"),
                sample_type="black",
                sample_method="level_ratio",
                params=params_snapshot,
                sample_count=len(selected),
                status="success",
                created_by=_get_username(request),
            )
            session.add(batch)
            await session.flush()

            for item in selected:
                session.add(SamplingResult(
                    batch_id=batch.id,
                    subject_id=item["subject_id"],
                    subject_name=item["subject_name"],
                    subject_type=item["subject_type"],
                    risk_level=item["risk_level"],
                    weight=None,
                    probability=None,
                    selected_reason=item["selected_reason"],
                ))

            # 覆盖刷新当前样本库黑名单分区（同一事务）
            from modules.governance.sampling.services.mixed_sampling import overwrite_library_partition
            now = datetime.utcnow() + timedelta(hours=8)  # 北京时间（UTC+8）
            await overwrite_library_partition(session, "black", selected, now)

            await session.commit()
    finally:
        lock.release()

    # DB 提交成功后再失效读缓存（顺序不能反：事务失败不应产生无意义失效）
    _bump_sampling_cache()

    async with db._session_factory() as session:
        await _audit(
            session, request,
            operation_type="blacklist_sampling_execute",
            operation_name="黑名单分级比例抽样",
            resource_id=batch.batch_no,
            after_data={"batch_no": batch.batch_no, "sample_count": len(selected), "quotas": quotas},
        )
    return {
        "success": True,
        "batch_id": batch.id,
        "batch_no": batch.batch_no,
        "count": len(selected),
        "quotas": quotas,
        "results": selected,
    }


# ── 白名单 PPS 抽样 ───────────────────────────────────────────────────

@router.post("/whitelist")
async def sample_whitelist(request: Request, payload: schemas.WhitelistSamplingRequest):
    params_snapshot = {
        "ratio": payload.ratio,
        "min_coverage_ratio": payload.min_coverage_ratio,
        "seed": payload.seed,
    }

    if _use_dev_store():
        return {"success": False, "error": "MySQL 未配置，抽样能力不可用"}

    # 同类型并发保护：两个白名单抽样不能同时覆盖样本库白分区
    lock = get_sampling_lock("white")
    if not await lock.acquire(timeout_seconds=10.0):
        raise HTTPException(status_code=409, detail="已有白名单抽样正在执行，请稍后再试")

    db = get_db()
    try:
        async with db._session_factory() as session:
            await _ensure_tables(session)
            rows = (await session.execute(
                select(Whitelist).where(Whitelist.status == 1)
            )).scalars().all()
            selected, _weights = whitelist_sampling.sample_whitelist(
                rows, payload.ratio, payload.seed, payload.min_coverage_ratio,
            )

            batch = SamplingBatch(
                batch_no=sampler_utils.generate_batch_no("white"),
                sample_type="white",
                sample_method="pps",
                params=params_snapshot,
                sample_count=len(selected),
                status="success",
                created_by=_get_username(request),
            )
            session.add(batch)
            await session.flush()

            for item in selected:
                session.add(SamplingResult(
                    batch_id=batch.id,
                    subject_id=item["subject_id"],
                    subject_name=item["subject_name"],
                    subject_type=item["subject_type"],
                    risk_level=None,
                    weight=item["weight"],
                    probability=item["probability"],
                    selected_reason=item["selected_reason"],
                ))
            # 回流：更新被抽中主体的 sampled_times / last_checked_at（同一事务）
            now = datetime.utcnow() + timedelta(hours=8)  # 北京时间（UTC+8）
            picked_names = {i["subject_name"] for i in selected}
            if picked_names:
                picked_rows = (await session.execute(
                    select(Whitelist).where(Whitelist.subject_name.in_(picked_names))
                )).scalars().all()
                for row in picked_rows:
                    row.sampled_times = (row.sampled_times or 0) + 1
                    row.last_checked_at = now

            # 覆盖刷新当前样本库白名单分区（同一事务）
            from modules.governance.sampling.services.mixed_sampling import overwrite_library_partition
            await overwrite_library_partition(session, "white", selected, now)

            await session.commit()
    finally:
        lock.release()

    # DB 提交成功后再失效读缓存
    _bump_sampling_cache()

    async with db._session_factory() as session:
        await _audit(
            session, request,
            operation_type="whitelist_sampling_execute",
            operation_name="白名单 PPS 抽样",
            resource_id=batch.batch_no,
            after_data={"batch_no": batch.batch_no, "sample_count": len(selected)},
        )
    return {
        "success": True,
        "batch_id": batch.id,
        "batch_no": batch.batch_no,
        "count": len(selected),
        "results": selected,
    }


# ── 批次与结果查询 ─────────────────────────────────────────────────────

@router.get("/batches")
async def list_batches(
    request: Request,
    sample_type: str | None = Query(default=None, description="black/white"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100, alias="pageSize"),
):
    if _use_dev_store():
        return {"total": 0, "data": []}

    # 读缓存：版本化键（抽样成功后 bump_data_version("sampling") 使旧键失效）
    dv = _sampling_data_version()
    cache_key = gov_key(
        "sampling:batches", "global", entity=sample_type or "all",
        data_version=dv,
        request_hash=gov_fingerprint({"page": page, "page_size": page_size}),
    )
    cached = gov_get(cache_key)
    if isinstance(cached, dict) and "total" in cached:
        return cached

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        query = select(SamplingBatch)
        if sample_type:
            query = query.where(SamplingBatch.sample_type == sample_type)
        total = (await session.execute(
            select(func.count()).select_from(query.subquery())
        )).scalar_one()
        rows = (await session.execute(
            query.order_by(SamplingBatch.id.desc()).offset((page - 1) * page_size).limit(page_size)
        )).scalars().all()
        payload = {
            "total": total,
            "data": [
                {
                    "id": r.id,
                    "batch_no": r.batch_no,
                    "sample_type": r.sample_type,
                    "sample_method": r.sample_method,
                    "params": r.params,
                    "sample_count": r.sample_count,
                    "status": r.status,
                    "created_by": r.created_by,
                    # 存储为 UTC，返回北京时间（UTC+8）与页面其余时间口径一致
                    "created_at": (r.created_at + timedelta(hours=8)).strftime("%Y-%m-%d %H:%M:%S") if r.created_at else None,
                }
                for r in rows
            ],
        }
        gov_set(cache_key, payload, ttl=SAMPLING_CACHE_TTL)
        return payload


def func_count(query):
    from sqlalchemy import func
    return func.count().select_from(query.subquery())


@router.get("/batches/{batch_id}/results")
async def get_batch_results(request: Request, batch_id: int):
    if _use_dev_store():
        return {"total": 0, "data": []}

    dv = _sampling_data_version()
    cache_key = gov_key("sampling:batch_result", "global", entity=str(batch_id), data_version=dv)
    cached = gov_get(cache_key)
    if isinstance(cached, dict) and "total" in cached:
        return cached

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        rows = (await session.execute(
            select(SamplingResult).where(SamplingResult.batch_id == batch_id)
        )).scalars().all()
        payload = {
            "total": len(rows),
            "data": [
                {
                    "id": r.id,
                    "subject_id": r.subject_id,
                    "subject_name": r.subject_name,
                    "subject_type": r.subject_type,
                    "risk_level": r.risk_level,
                    "weight": float(r.weight) if r.weight is not None else None,
                    "probability": float(r.probability) if r.probability is not None else None,
                    "selected_reason": r.selected_reason,
                }
                for r in rows
            ],
        }
        gov_set(cache_key, payload, ttl=SAMPLING_CACHE_TTL)
        return payload


# ── 联合抽样（legacy）：已由黑/白名单页独立抽样替代，保留兼容旧调用方 ──

@router.post(
    "/mixed",
    deprecated=True,
)
async def sample_mixed_endpoint(request: Request, payload: schemas.MixedSamplingRequest):
    if _use_dev_store():
        return {"success": False, "error": "MySQL 未配置，抽样能力不可用"}

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        from modules.governance.sampling.services.mixed_sampling import sample_mixed

        seed = payload.seed if payload.seed is not None else (
            payload.blacklist.seed or payload.whitelist.seed
        )
        result = await sample_mixed(
            session,
            black_level_ratio=payload.blacklist.level_ratio,
            white_ratio=payload.whitelist.ratio,
            white_min_coverage=payload.whitelist.min_coverage_ratio,
            seed=seed,
            username=_get_username(request),
        )
        await _audit(
            session,
            request,
            operation_type="mixed_sampling_execute",
            operation_name="黑白名单联合抽样",
            resource_id=result.get("batch_no"),
            after_data={"black_count": result["black_count"], "white_count": result["white_count"]},
        )
        return result


# ── 抽样预览 + 确认导入（弹窗剔除后入库）───────────────────────────

@router.post("/mixed/preview")
async def sample_mixed_preview(request: Request, payload: schemas.MixedSamplingRequest):
    """联合抽样预览（dry-run）：计算候选结果但不写样本库。

    前端展示确认弹窗，用户可剔除部分主体后调用 /mixed/confirm 导入。
    """
    if _use_dev_store():
        return {"success": False, "error": "MySQL 未配置，抽样能力不可用"}

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        from modules.governance.sampling.services.mixed_sampling import (
            _serialize_candidates,
            compute_mixed_candidates,
        )

        seed = payload.seed if payload.seed is not None else (
            payload.blacklist.seed or payload.whitelist.seed
        )
        candidates = await compute_mixed_candidates(
            session,
            black_level_ratio=payload.blacklist.level_ratio,
            white_ratio=payload.whitelist.ratio,
            white_min_coverage=payload.whitelist.min_coverage_ratio,
            seed=seed,
        )
        results = _serialize_candidates(
            candidates["black_selected"], candidates["white_selected"],
        )
        await _audit(
            session,
            request,
            operation_type="mixed_sampling_preview",
            operation_name="黑白名单联合抽样预览",
            after_data={"total": len(results)},
        )
        return {
            "success": True,
            "black_count": len(candidates["black_selected"]),
            "white_count": len(candidates["white_selected"]),
            "total": len(results),
            "sample_time": candidates["now"].strftime("%Y-%m-%d %H:%M:%S"),
            "quotas": candidates["quotas"],
            "results": results,
        }


@router.post("/mixed/confirm")
async def sample_mixed_confirm(request: Request, payload: schemas.MixedConfirmRequest):
    """抽样确认导入：按预览弹窗剔除后的最终列表覆盖刷新样本库。"""
    if _use_dev_store():
        return {"success": False, "error": "MySQL 未配置，抽样能力不可用"}

    if not payload.items:
        return {"success": False, "error": "确认导入的样本列表为空"}

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        from datetime import datetime, timedelta

        from modules.governance.sampling.services.mixed_sampling import apply_confirmed_samples

        black_selected = [
            {
                "subject_id": i.subject_id,
                "subject_name": i.subject_name,
                "subject_type": i.subject_type,
                "risk_level": i.risk_level,
                "selected_reason": i.sample_reason,
            }
            for i in payload.items
            if i.source_type == "black"
        ]
        white_selected = [
            {
                "subject_id": i.subject_id,
                "subject_name": i.subject_name,
                "subject_type": i.subject_type,
                "weight": i.weight,
                "selected_reason": i.sample_reason,
            }
            for i in payload.items
            if i.source_type == "white"
        ]
        now = datetime.utcnow() + timedelta(hours=8)
        result = await apply_confirmed_samples(
            session,
            black_selected=black_selected,
            white_selected=white_selected,
            quotas=payload.black_level_ratio or {},
            white_ratio=payload.white_ratio,
            white_min_coverage=payload.white_min_coverage,
            seed=payload.seed,
            now=now,
            username=_get_username(request),
        )
        await _audit(
            session,
            request,
            operation_type="mixed_sampling_confirm",
            operation_name="黑白名单抽样确认导入样本库",
            resource_id=result.get("batch_no"),
            after_data={
                "black_count": result["black_count"],
                "white_count": result["white_count"],
                "total": result["total"],
            },
        )
        await session.commit()
        return result


# ── 当前监管样本库查询（P5-4）──────────────────────────────────────────

@router.get("/library/{row_id}/detail")
async def sample_library_detail(request: Request, row_id: int,
                                page_size: int = Query(default=20, ge=1, le=200, alias="pageSize")):
    """样本库主体详情：抽样信息 + 工商基础 + 上市信息 + 股东首屏。

    样本库行只有主体名（无内码），先按名称/名单反查企业内码，再关联三张导入表。
    """
    if _use_dev_store():
        return {"success": False, "error": "MySQL 未配置，主体详情不可用"}

    from db.models import CurrentSampleLibrary
    from modules.governance.subject_detail_service import collect_subject_detail, resolve_inner_code_by_name

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        row = (await session.execute(
            select(CurrentSampleLibrary).where(CurrentSampleLibrary.id == row_id)
        )).scalars().first()
        if not row:
            raise HTTPException(status_code=404, detail="记录不存在")

        inner_code = await resolve_inner_code_by_name(session, row.subject_name)
        detail = await collect_subject_detail(
            session,
            inner_code=inner_code,
            subject_name=row.subject_name,
            page_size=page_size,
        )
        await _audit(
            session, request,
            operation_type="sample_library_detail_view",
            operation_name="查看样本库主体详情",
            resource_id=str(row.id),
            after_data={"subject_name": row.subject_name, "source_type": row.source_type},
        )
        return {
            "success": True,
            "sample": {
                "id": row.id,
                "subject_name": row.subject_name,
                "subject_type": row.subject_type,
                "source_type": row.source_type,
                "risk_level": row.risk_level,
                "weight": float(row.weight) if row.weight is not None else None,
                "sample_reason": row.sample_reason,
                "sample_time": row.sample_time.strftime("%Y-%m-%d %H:%M:%S") if row.sample_time else None,
            },
            "resolved_inner_code": inner_code,
            **detail,
        }


@router.get("/library/{row_id}/shareholders")
async def sample_library_shareholders(
    request: Request,
    row_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200, alias="pageSize"),
):
    """样本库主体股东信息分页（详情抽屉翻页用）。"""
    if _use_dev_store():
        return {"success": False, "error": "MySQL 未配置，主体详情不可用"}

    from db.models import CurrentSampleLibrary
    from modules.governance.subject_detail_service import collect_shareholders, resolve_inner_code_by_name

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        row = (await session.execute(
            select(CurrentSampleLibrary).where(CurrentSampleLibrary.id == row_id)
        )).scalars().first()
        if not row:
            raise HTTPException(status_code=404, detail="记录不存在")

        inner_code = await resolve_inner_code_by_name(session, row.subject_name)
        payload = await collect_shareholders(
            session, inner_code=inner_code, subject_name=row.subject_name,
            page=page, page_size=page_size,
        )
        return {"success": True, **payload}


@router.get("/library")
async def get_sample_library(
    request: Request,
    source_type: str | None = Query(default=None, description="black/white"),
    keyword: str | None = Query(default=None, description="主体名称关键词"),
    page: int = Query(default=1, ge=1),
    pageSize: int = Query(default=20, ge=1, le=100),
    sort_by: str | None = Query(default=None, description="risk_level/sample_time"),
    sortOrder: str = Query(default="desc", description="asc/desc"),
):
    if _use_dev_store():
        return {"total": 0, "data": [], "stats": {
            "black_count": 0, "white_count": 0, "sample_time": None,
            "black_sample_time": None, "white_sample_time": None,
        }}

    dv = _sampling_data_version()
    cache_key = gov_key(
        "sampling:library", "global",
        data_version=dv,
        request_hash=gov_fingerprint({
            "source_type": source_type, "keyword": keyword,
            "page": page, "pageSize": pageSize,
            "sort_by": sort_by, "sortOrder": sortOrder,
        }),
    )
    cached = gov_get(cache_key)
    if isinstance(cached, dict) and "total" in cached:
        return cached

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        from modules.governance.sampling.services.mixed_sampling import get_sample_library

        payload = await get_sample_library(
            session, page, pageSize, source_type, keyword,
            sort_by=sort_by, sort_order=sortOrder,
        )
        gov_set(cache_key, payload, ttl=SAMPLING_CACHE_TTL)
        return payload
