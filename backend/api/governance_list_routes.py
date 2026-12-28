"""风险监管名单（黑名单/白名单）管理 API — Phase 2

- 数据落 MySQL（db.models.Blacklist / Whitelist）
- 复用 services.audit_service.write_operation_log 记录操作审计
- 未配置 MySQL 时使用内存 dev store 兜底（与 admin 模块一致）
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import threading
from datetime import datetime
from typing import Any

import openpyxl
from fastapi import APIRouter, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from db import get_db, is_mysql_configured
from db.models import (
    Base,
    Blacklist,
    Whitelist,
    WlCompanyBasic,
    WlListingInfo,
    WlShareholder,
)
from modules.governance import subject_detail_service as _detail
from modules.governance.identity_key import build_identity_key
from modules.governance.sampling import schemas
from services.audit_service import write_operation_log

# 主体详情共享实现（黑名单 / 白名单 / 样本库三处复用）
_parse_extra = _detail.parse_extra
_fmt_date = _detail.fmt_date
_fmt_status = _detail.fmt_status
_inner_code_candidates = _detail.inner_code_candidates
_wl_basic_scope = _detail.basic_scope
_wl_listing_scope = _detail.listing_scope
_wl_shareholder_scope = _detail.shareholder_scope
_wl_basic_payload = _detail.basic_payload
_wl_listing_payload = _detail.listing_payload
_wl_shareholder_payload = _detail.shareholder_payload
_dedupe_listings = _detail.dedupe_listings
LISTING_DISPLAY_LIMIT = _detail.LISTING_DISPLAY_LIMIT
LIST_STATUS_LABELS = _detail.LIST_STATUS_LABELS
HOLDER_TYPE_LABELS = _detail.HOLDER_TYPE_LABELS

router = APIRouter(prefix="/api/v1/governance/list", tags=["governance-list"])


# ── 请求模型 ──────────────────────────────────────────────────────────

class BlacklistPayload(BaseModel):
    subject_name: str = Field(..., min_length=1, max_length=255)
    subject_id: str | None = Field(default=None, max_length=64)
    subject_type: str = Field(default="COMPANY", max_length=32)
    risk_level: int = Field(default=1, ge=1, le=5)
    risk_score: float | None = Field(default=None, ge=0, le=1)
    reason: str | None = Field(default=None, max_length=500)
    source: str = Field(default="manual", max_length=32)
    source_file: str | None = Field(default=None, max_length=255)
    status: int = Field(default=1, ge=0, le=1)
    # ── 协同监管分析全属性（可选）──
    inner_code: str | None = Field(default=None, max_length=64)
    analysis_id: str | None = Field(default=None, max_length=64)
    event_id: str | None = Field(default=None, max_length=64)
    community_score: float | None = Field(default=None, ge=0, le=1)
    transmission_score: float | None = Field(default=None, ge=0, le=1)
    evidence_summary: str | None = Field(default=None, max_length=500)
    algorithm_version: str | None = Field(default=None, max_length=32)
    threshold_version: str | None = Field(default=None, max_length=32)
    source_attributes: dict[str, Any] | None = Field(
        default=None, description="来源属性快照（图谱节点属性/分析信号）"
    )


class WhitelistPayload(BaseModel):
    subject_name: str = Field(..., min_length=1, max_length=255)
    subject_id: str | None = Field(default=None, max_length=64)
    subject_type: str = Field(default="COMPANY", max_length=32)
    weight: float | None = Field(default=None, ge=0, le=1)
    sampled_times: int = Field(default=0, ge=0)
    reason: str | None = Field(default=None, max_length=500)
    source: str = Field(default="manual", max_length=32)
    status: int = Field(default=1, ge=0, le=1)


# ── dev 内存兜底 ──────────────────────────────────────────────────────

class _DevListStore:
    """无 MySQL 时的内存兜底（仅开发模式使用）。"""

    def __init__(self) -> None:
        self._black: dict[int, dict[str, Any]] = {}
        self._white: dict[int, dict[str, Any]] = {}
        self._next_id = 1
        self._lock = threading.Lock()

    def _serialize(self, row: dict[str, Any]) -> dict[str, Any]:
        return {k: (v.strftime("%Y-%m-%d %H:%M:%S") if isinstance(v, datetime) else v) for k, v in row.items()}

    def list(self, kind: str, keyword: str | None, risk_level: int | None, source: str | None,
             status: int | None, page: int, page_size: int) -> dict[str, Any]:
        store = self._black if kind == "blacklist" else self._white
        rows = list(store.values())
        if keyword:
            rows = [r for r in rows if keyword in str(r.get("subject_name", ""))]
        if risk_level is not None and kind == "blacklist":
            rows = [r for r in rows if r.get("risk_level") == risk_level]
        if source:
            rows = [r for r in rows if r.get("source") == source]
        if status is not None:
            rows = [r for r in rows if r.get("status") == status]
        rows.sort(key=lambda r: r["id"], reverse=True)
        level_stats: dict[int, int] = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}
        if kind == "blacklist":
            for r in rows:
                lv = r.get("risk_level")
                if lv in level_stats:
                    level_stats[int(lv)] += 1
        start = (page - 1) * page_size
        return {
            "total": len(rows),
            "level_stats": level_stats,
            "data": [self._serialize(r) for r in rows[start:start + page_size]],
        }

    def create(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._next_id += 1
            row = {"id": self._next_id, "created_at": datetime.now(), "updated_at": datetime.now(), **payload}
            (self._black if kind == "blacklist" else self._white)[row["id"]] = row
            return self._serialize(row)

    def update(self, kind: str, row_id: int, payload: dict[str, Any]) -> dict[str, Any]:
        store = self._black if kind == "blacklist" else self._white
        row = store.get(row_id)
        if not row:
            raise HTTPException(status_code=404, detail="记录不存在")
        row.update(payload)
        row["updated_at"] = datetime.now()
        return self._serialize(row)

    def delete(self, kind: str, row_id: int) -> None:
        store = self._black if kind == "blacklist" else self._white
        row = store.get(row_id)
        if not row:
            raise HTTPException(status_code=404, detail="记录不存在")
        row["status"] = 0
        row["updated_at"] = datetime.now()


_dev_store = _DevListStore()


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
                 after_data: dict | None = None, result: str = "SUCCESS") -> None:
    try:
        await write_operation_log(
            session,
            operation_type=operation_type,
            username=_get_username(request),
            operation_name=operation_name,
            resource_type="governance_list",
            resource_id=resource_id,
            request_method=request.method,
            request_path=request.url.path,
            ip_address=request.client.host if request.client else None,
            after_data=after_data,
            result=result,
        )
    except Exception:
        pass


# ── 黑名单 ────────────────────────────────────────────────────────────

@router.get("/blacklist")
async def list_blacklist(
    request: Request,
    keyword: str | None = Query(default=None),
    risk_level: int | None = Query(default=None, ge=1, le=5),
    source: str | None = Query(default=None),
    status: int | None = Query(default=None, ge=0, le=1),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100, alias="pageSize"),
):
    if _use_dev_store():
        return _dev_store.list("blacklist", keyword, risk_level, source, status, page, page_size)

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        query = select(Blacklist)
        if keyword:
            query = query.where(Blacklist.subject_name.like(f"%{keyword}%"))
        if risk_level is not None:
            query = query.where(Blacklist.risk_level == risk_level)
        if source:
            query = query.where(Blacklist.source == source)
        # 默认只返回生效记录；显式传 status 才查对应状态（软删除数据保留可追溯）
        if status is not None:
            query = query.where(Blacklist.status == status)
        else:
            query = query.where(Blacklist.status == 1)
        total = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
        # 风险等级分布：按当前筛选条件做全量统计（不受分页影响，五档合计=total）
        level_stats: dict[int, int] = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}
        _level_sub = query.with_only_columns(Blacklist.risk_level).subquery()
        for _lv, _cnt in (await session.execute(
            select(_level_sub.c.risk_level, func.count()).group_by(_level_sub.c.risk_level)
        )).all():
            if _lv in level_stats:
                level_stats[int(_lv)] = int(_cnt)
        rows = (await session.execute(
            query.order_by(Blacklist.id.desc()).offset((page - 1) * page_size).limit(page_size)
        )).scalars().all()
        return {
            "total": total,
            "level_stats": level_stats,
            "data": [
                {
                    "id": r.id,
                    "subject_id": r.subject_id,
                    "subject_name": r.subject_name,
                    "subject_type": r.subject_type,
                    "risk_level": r.risk_level,
                    "risk_score": float(r.risk_score) if r.risk_score is not None else None,
                    "reason": r.reason,
                    "source": r.source,
                    "source_file": r.source_file,
                    "inner_code": r.inner_code,
                    "evidence_summary": r.evidence_summary,
                    "status": r.status,
                    "created_by": r.created_by,
                    "updated_by": r.updated_by,
                    "created_at": r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else None,
                    "updated_at": r.updated_at.strftime("%Y-%m-%d %H:%M:%S") if r.updated_at else None,
                }
                for r in rows
            ],
        }


@router.post("/blacklist")
async def create_blacklist(request: Request, payload: BlacklistPayload):
    username = _get_username(request)
    if _use_dev_store():
        row = _dev_store.create("blacklist", {**payload.model_dump(), "created_by": username, "updated_by": username})
        return {"success": True, "data": row}

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        # 同名生效记录去重：若已存在生效记录则复用更新
        existing = (await session.execute(
            select(Blacklist).where(
                Blacklist.subject_name == payload.subject_name, Blacklist.status == 1,
            )
        )).scalars().first()
        if existing:
            existing.risk_level = payload.risk_level
            existing.risk_score = payload.risk_score
            existing.subject_id = payload.subject_id or existing.subject_id
            existing.subject_type = payload.subject_type
            existing.reason = payload.reason
            existing.source = payload.source
            existing.source_file = payload.source_file or existing.source_file
            # 协同监管全属性：按需合并（不覆盖已有非空值）
            existing.inner_code = payload.inner_code or existing.inner_code
            existing.analysis_id = payload.analysis_id or existing.analysis_id
            existing.event_id = payload.event_id or existing.event_id
            existing.community_score = payload.community_score if payload.community_score is not None else existing.community_score
            existing.transmission_score = (
                payload.transmission_score if payload.transmission_score is not None else existing.transmission_score
            )
            existing.evidence_summary = payload.evidence_summary or existing.evidence_summary
            existing.algorithm_version = payload.algorithm_version or existing.algorithm_version
            existing.threshold_version = payload.threshold_version or existing.threshold_version
            if payload.source_attributes:
                merged = dict(existing.source_attributes or {})
                merged.update(payload.source_attributes)
                existing.source_attributes = merged
            existing.updated_by = username
            existing.updated_at = datetime.utcnow()
            row = existing
            created = False
        else:
            row = Blacklist(
                subject_id=payload.subject_id,
                subject_name=payload.subject_name,
                subject_type=payload.subject_type,
                risk_level=payload.risk_level,
                risk_score=payload.risk_score,
                reason=payload.reason,
                source=payload.source,
                source_file=payload.source_file,
                status=payload.status,
                inner_code=payload.inner_code or None,
                identity_key=build_identity_key(payload.subject_name, payload.inner_code),
                analysis_id=payload.analysis_id,
                event_id=payload.event_id,
                community_score=payload.community_score,
                transmission_score=payload.transmission_score,
                evidence_summary=payload.evidence_summary,
                algorithm_version=payload.algorithm_version,
                threshold_version=payload.threshold_version,
                source_attributes=payload.source_attributes,
                created_by=username,
                updated_by=username,
            )
            session.add(row)
            created = True
        await session.commit()
        await session.refresh(row)
        await _audit(
            session, request,
            operation_type="blacklist_create" if created else "blacklist_update",
            operation_name="新增黑名单" if created else "更新黑名单（同名合并）",
            resource_id=str(row.id),
            after_data={"subject_name": row.subject_name, "risk_level": row.risk_level},
        )
        return {"success": True, "id": row.id, "created": created}


@router.put("/blacklist/{row_id}")
async def update_blacklist(request: Request, row_id: int, payload: BlacklistPayload):
    username = _get_username(request)
    if _use_dev_store():
        return {"success": True, "data": _dev_store.update("blacklist", row_id, {**payload.model_dump(), "updated_by": username})}

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        row = (await session.execute(select(Blacklist).where(Blacklist.id == row_id))).scalars().first()
        if not row:
            raise HTTPException(status_code=404, detail="记录不存在")
        row.subject_name = payload.subject_name
        row.subject_id = payload.subject_id
        row.subject_type = payload.subject_type
        row.risk_level = payload.risk_level
        row.risk_score = payload.risk_score
        row.reason = payload.reason
        row.source = payload.source
        row.source_file = payload.source_file
        row.status = payload.status
        row.inner_code = payload.inner_code or row.inner_code
        row.evidence_summary = payload.evidence_summary or row.evidence_summary
        if payload.source_attributes:
            merged = dict(row.source_attributes or {})
            merged.update(payload.source_attributes)
            row.source_attributes = merged
        row.updated_by = username
        row.updated_at = datetime.utcnow()
        await session.commit()
        await _audit(session, request, "blacklist_update", "修改黑名单", str(row_id))
        return {"success": True, "id": row.id}


@router.delete("/blacklist/{row_id}")
async def delete_blacklist(request: Request, row_id: int):
    username = _get_username(request)
    if _use_dev_store():
        _dev_store.delete("blacklist", row_id)
        return {"success": True}

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        row = (await session.execute(select(Blacklist).where(Blacklist.id == row_id))).scalars().first()
        if not row:
            raise HTTPException(status_code=404, detail="记录不存在")
        row.status = 0
        row.updated_by = username
        row.updated_at = datetime.utcnow()
        await session.commit()
        await _audit(session, request, "blacklist_delete", "移出黑名单", str(row_id))
        return {"success": True}


def _parse_blacklist_rows(content: bytes) -> list[tuple]:
    """同步解析黑名单 Excel（在线程池中执行）：返回首行为表头的行列表。"""
    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    ws = wb.worksheets[0]
    rows = [r for r in ws.iter_rows(values_only=True)]
    wb.close()
    return rows


@router.post("/blacklist/import")
async def import_blacklist(
    request: Request,
    file: UploadFile = File(..., description="黑名单 Excel（.xlsx）"),
):
    """黑名单 Excel 批量导入：表头映射 → 逐行校验 → UPSERT → 结果报告 + 审计。"""
    if _use_dev_store():
        return {"success": False, "error": "MySQL 未配置，导入能力不可用"}
    if not (file.filename or "").lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="仅支持 .xlsx 文件")

    content = await file.read()
    try:
        rows_list = await asyncio.to_thread(_parse_blacklist_rows, content)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Excel 解析失败：{exc}")
    if not rows_list:
        raise HTTPException(status_code=400, detail="Excel 为空")
    header_row = rows_list[0]
    rows_iter = iter(rows_list[1:])

    # ── 表头映射（容错别名）──────────────────────────────────────────
    ALIASES: dict[str, list[str]] = {
        "subject_name": ["主体名称", "企业名称", "公司名称", "主体", "名称"],
        "subject_type": ["主体类型", "类型"],
        "risk_level": ["风险等级", "等级"],
        "risk_score": ["风险评分", "评分", "分数"],
        "reason": ["纳入原因", "原因", "风险原因"],
        "source_file": ["来源文件", "文件"],
    }
    col_map: dict[str, int] = {}
    for idx, head in enumerate(header_row):
        if head is None:
            continue
        name = str(head).strip().rstrip('*').strip()
        for field, aliases in ALIASES.items():
            if name in aliases and field not in col_map:
                col_map[field] = idx
                break
    if "subject_name" not in col_map:
        raise HTTPException(status_code=400, detail="缺少必填列「主体名称」")
    if "risk_level" not in col_map:
        raise HTTPException(status_code=400, detail="缺少必填列「风险等级」")

    def cell(row: tuple, field: str) -> Any:
        idx = col_map.get(field)
        if idx is None or idx >= len(row):
            return None
        val = row[idx]
        if val is None:
            return None
        if isinstance(val, str):
            val = val.strip()
            if not val:
                return None
        return val

    # 默认评分分档
    DEFAULT_SCORE = {1: 0.2, 2: 0.4, 3: 0.6, 4: 0.8, 5: 0.9}

    total = 0
    inserted = 0
    updated = 0
    failed = 0
    duplicates = 0
    errors: list[dict[str, Any]] = []

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        existing = (await session.execute(select(Blacklist))).scalars().all()
        by_name: dict[str, Blacklist] = {}
        for r in existing:
            key = (r.subject_name or "").strip()
            if key:
                by_name.setdefault(key, r)

        # 第一阶段：逐行解析校验，文件内同名行合并（后出现覆盖先出现），避免重复导入
        file_rows: dict[str, dict[str, Any]] = {}
        first_line: dict[str, int] = {}
        for line_no, row in enumerate(rows_iter, start=2):
            if row is None or all(v is None or str(v).strip() == "" for v in row):
                continue
            total += 1
            name_raw = cell(row, "subject_name")
            lv_raw = cell(row, "risk_level")
            if not name_raw:
                failed += 1
                errors.append({"row": line_no, "reason": "主体名称为空"})
                continue
            name = str(name_raw)[:255]
            if name in file_rows:
                duplicates += 1
            else:
                first_line[name] = line_no
            try:
                lv = int(float(lv_raw))
            except (TypeError, ValueError):
                failed += 1
                errors.append({"row": line_no, "reason": f"风险等级非法：{lv_raw!r}"})
                continue
            if lv < 1 or lv > 5:
                failed += 1
                errors.append({"row": line_no, "reason": f"风险等级越界：{lv}（须为 1-5）"})
                continue
            score_raw = cell(row, "risk_score")
            try:
                score = float(score_raw) if score_raw is not None else DEFAULT_SCORE[lv]
            except (TypeError, ValueError):
                score = DEFAULT_SCORE[lv]
            if score < 0 or score > 1:
                failed += 1
                errors.append({"row": line_no, "reason": f"风险评分越界：{score}"})
                continue
            s_type_raw = cell(row, "subject_type")
            s_type = str(s_type_raw).upper() if s_type_raw else "COMPANY"
            if s_type not in ("COMPANY", "PERSON", "EVENT"):
                s_type = "COMPANY"
            reason = str(cell(row, "reason"))[:500] if cell(row, "reason") else None
            source_file = str(cell(row, "source_file"))[:255] if cell(row, "source_file") else None
            # 同名后行覆盖前行（以最后一条为准）
            file_rows[name] = {
                "name": name,
                "s_type": s_type,
                "lv": lv,
                "score": score,
                "reason": reason,
                "source_file": source_file,
            }

        # 第二阶段：按主体名称 UPSERT（文件内已去重）
        for name, data in file_rows.items():
            row_obj = by_name.get(name)
            if row_obj is not None:
                row_obj.risk_level = data["lv"]
                row_obj.risk_score = data["score"]
                row_obj.reason = data["reason"]
                row_obj.source_file = data["source_file"] or row_obj.source_file
                row_obj.source = "import"
                row_obj.status = 1
                row_obj.updated_by = _get_username(request)
                row_obj.updated_at = datetime.utcnow()
                updated += 1
            else:
                session.add(Blacklist(
                    subject_name=data["name"],
                    subject_type=data["s_type"],
                    risk_level=data["lv"],
                    risk_score=data["score"],
                    reason=data["reason"],
                    source="import",
                    source_file=data["source_file"],
                    status=1,
                    identity_key=build_identity_key(data["name"]),
                    created_by=_get_username(request),
                ))
                inserted += 1
        await session.commit()
        await _audit(
            session, request,
            operation_type="blacklist_excel_import",
            operation_name="黑名单 Excel 批量导入",
            resource_id=file.filename,
            after_data={
                "total": total, "inserted": inserted, "updated": updated,
                "failed": failed, "duplicates": duplicates,
            },
        )

    return {
        "success": True,
        "total": total,
        "inserted": inserted,
        "updated": updated,
        "failed": failed,
        "duplicates": duplicates,
        "errors": errors,
    }


# ── 黑名单主体详情（与白名单一致：工商基础 / 上市信息 / 股东信息）──────
#
# 协同监管分析产出的风险主体会把「全部属性」写入 blacklist.source_attributes，
# 详情接口在此之上再按 inner_code（企业内码）→ subject_name（名称兜底）
# 关联 wl_company_basic / wl_listing_info / wl_shareholder 三张导入表。

def _bl_detail_row(row: Blacklist) -> dict[str, Any]:
    return {
        "id": row.id,
        "subject_name": row.subject_name,
        "subject_type": row.subject_type,
        "subject_id": row.subject_id,
        "risk_level": row.risk_level,
        "risk_score": float(row.risk_score) if row.risk_score is not None else None,
        "reason": row.reason,
        "source": row.source,
        "source_file": row.source_file,
        "status": row.status,
        "inner_code": row.inner_code,
        "analysis_id": row.analysis_id,
        "event_id": row.event_id,
        "community_score": float(row.community_score) if row.community_score is not None else None,
        "transmission_score": float(row.transmission_score) if row.transmission_score is not None else None,
        "algorithm_version": row.algorithm_version,
        "threshold_version": row.threshold_version,
        "evidence_summary": row.evidence_summary,
        "check_count": row.check_count,
        "last_checked_at": row.last_checked_at.strftime("%Y-%m-%d %H:%M:%S") if row.last_checked_at else None,
        "created_at": row.created_at.strftime("%Y-%m-%d %H:%M:%S") if row.created_at else None,
        "updated_at": row.updated_at.strftime("%Y-%m-%d %H:%M:%S") if row.updated_at else None,
        "source_attributes": _parse_extra(row.source_attributes) or None,
    }


def _attr_inner_code(attrs: dict[str, Any] | None) -> str | None:
    """从来源属性快照里取可用作内码对齐的标识（信用代码/注册号）。"""
    if not attrs:
        return None
    for key in ("ORGNUM", "CREDIT_CODE", "credit_code", "inner_code", "REG_NUM"):
        value = attrs.get(key)
        if value:
            text = str(value).strip()
            if text:
                return text
    return None


async def _resolve_inner_code(session: AsyncSession, row: Blacklist) -> str | None:
    """解析主体企业内码：名单字段 → 来源属性信用代码 → 工商表反查。"""
    if row.inner_code:
        return row.inner_code
    attrs = _parse_extra(row.source_attributes)
    code = _attr_inner_code(attrs)
    if code:
        basic = (await session.execute(
            select(WlCompanyBasic).where(WlCompanyBasic.credit_code == code)
        )).scalars().first()
        if basic and basic.inner_code:
            return basic.inner_code
    # 兜底：按主体名反查（工商表 → 白名单/黑名单内码），便于命中索引与展示内码
    return await _detail.resolve_inner_code_by_name(session, row.subject_name, code)


@router.get("/blacklist/{row_id}/detail")
async def blacklist_detail(request: Request, row_id: int,
                           page_size: int = Query(default=20, ge=1, le=200, alias="pageSize")):
    """黑名单主体详情：名单与分析属性 + 工商基础（1:1）+ 上市信息（1:N）+ 股东首屏。"""
    if _use_dev_store():
        return {"success": False, "error": "MySQL 未配置，主体详情不可用"}

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        row = (await session.execute(
            select(Blacklist).where(Blacklist.id == row_id)
        )).scalars().first()
        if not row:
            raise HTTPException(status_code=404, detail="记录不存在")

        inner_code = await _resolve_inner_code(session, row)

        basic: WlCompanyBasic | None = (await session.execute(
            _wl_basic_scope(select(WlCompanyBasic), inner_code, row.subject_name)
            .order_by(WlCompanyBasic.id.asc())
        )).scalars().first()

        listings_raw = (await session.execute(
            _wl_listing_scope(select(WlListingInfo), inner_code, row.subject_name)
            .order_by(WlListingInfo.id.asc())
        )).scalars().all()
        listings, listings_total = _dedupe_listings(list(listings_raw))

        sh_query = _wl_shareholder_scope(select(WlShareholder), inner_code, row.subject_name)
        sh_total = (await session.execute(
            select(func.count()).select_from(sh_query.subquery())
        )).scalar_one()
        shareholders = (await session.execute(
            sh_query.order_by(WlShareholder.id.asc()).limit(page_size)
        )).scalars().all()

        await _audit(
            session, request,
            operation_type="blacklist_detail_view",
            operation_name="查看黑名单主体详情",
            resource_id=str(row.id),
            after_data={"subject_name": row.subject_name, "inner_code": inner_code},
        )
        return {
            "success": True,
            "blacklist": _bl_detail_row(row),
            "resolved_inner_code": inner_code,
            "basic": _wl_basic_payload(basic) if basic else None,
            "listings": [_wl_listing_payload(x) for x in listings],
            "listings_total": listings_total,
            "shareholders": {
                "total": sh_total,
                "page": 1,
                "pageSize": page_size,
                "items": [_wl_shareholder_payload(x) for x in shareholders],
            },
        }


@router.get("/blacklist/{row_id}/shareholders")
async def blacklist_shareholders(
    request: Request,
    row_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200, alias="pageSize"),
):
    """黑名单主体股东信息分页（详情抽屉翻页用）。"""
    if _use_dev_store():
        return {"success": False, "error": "MySQL 未配置，主体详情不可用"}

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        row = (await session.execute(
            select(Blacklist).where(Blacklist.id == row_id)
        )).scalars().first()
        if not row:
            raise HTTPException(status_code=404, detail="记录不存在")

        inner_code = await _resolve_inner_code(session, row)
        sh_query = _wl_shareholder_scope(select(WlShareholder), inner_code, row.subject_name)
        total = (await session.execute(
            select(func.count()).select_from(sh_query.subquery())
        )).scalar_one()
        rows = (await session.execute(
            sh_query.order_by(WlShareholder.id.asc())
            .offset((page - 1) * page_size).limit(page_size)
        )).scalars().all()
        return {
            "success": True,
            "total": total,
            "page": page,
            "pageSize": page_size,
            "items": [_wl_shareholder_payload(x) for x in rows],
        }


@router.get("/blacklist/import-template")
async def blacklist_import_template():
    """生成黑名单批量导入 Excel 模板（Sheet1 黑名单 + Sheet2 填写说明）。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "黑名单"
    headers = ["主体名称*", "主体类型", "风险等级*", "风险评分", "纳入原因", "来源文件"]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = openpyxl.styles.Font(bold=True)
        cell.fill = openpyxl.styles.PatternFill("solid", fgColor="DDEBF7")
    ws.append(["某某集团股份有限公司", "COMPANY", 5, 0.92, "信息披露重大违规", "行政处罚决定书.pdf"])
    ws.append(["某某科技公司", "COMPANY", 3, "", "财务异常，需关注", ""])  # 评分缺省按等级默认
    widths = [30, 14, 12, 12, 40, 30]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w

    ws2 = wb.create_sheet("填写说明")
    notes = [
        ["字段", "必填", "说明"],
        ["主体名称", "√", "唯一匹配键；与已有记录同名时更新该记录（并恢复为生效）"],
        ["主体类型", "", "COMPANY（企业）/ PERSON（个人）/ EVENT（事件）；缺省 COMPANY"],
        ["风险等级", "√", "1-5（Ⅰ低 → Ⅴ高）；超出范围该行计入失败"],
        ["风险评分", "", "0-1 小数；缺省按等级给默认分（1级0.2 / 2级0.4 / 3级0.6 / 4级0.8 / 5级0.9）"],
        ["纳入原因", "", "≤500 字"],
        ["来源文件", "", "如：行政处罚决定书.pdf"],
        ["", "", ""],
        ["提示", "", "错误行不会中断导入；导入结果会返回每行失败原因"],
    ]
    for row in notes:
        ws2.append(row)
    for cell in ws2[1]:
        cell.font = openpyxl.styles.Font(bold=True)
    ws2.column_dimensions["A"].width = 12
    ws2.column_dimensions["B"].width = 8
    ws2.column_dimensions["C"].width = 70

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="blacklist_import_template.xlsx"'},
    )


@router.get("/blacklist/export")
async def export_blacklist(
    request: Request,
    keyword: str | None = Query(default=None),
    risk_level: int | None = Query(default=None, ge=1, le=5),
):
    if _use_dev_store():
        data = _dev_store.list("blacklist", keyword, risk_level, None, None, 1, 10000)["data"]
    else:
        db = get_db()
        async with db._session_factory() as session:
            await _ensure_tables(session)
            query = select(Blacklist)
            if keyword:
                query = query.where(Blacklist.subject_name.like(f"%{keyword}%"))
            if risk_level is not None:
                query = query.where(Blacklist.risk_level == risk_level)
            rows = (await session.execute(query.order_by(Blacklist.id.desc()))).scalars().all()
            data = [
                {
                    "subject_name": r.subject_name,
                    "subject_type": r.subject_type,
                    "risk_level": r.risk_level,
                    "risk_score": float(r.risk_score) if r.risk_score is not None else None,
                    "reason": r.reason,
                    "source": r.source,
                    "status": r.status,
                }
                for r in rows
            ]
    await _dev_audit_noop(request, "blacklist_export", "导出黑名单")
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["主体名称", "主体类型", "风险等级", "风险评分", "原因", "来源", "状态"])
    for row in data:
        writer.writerow([
            row.get("subject_name", ""), row.get("subject_type", ""),
            row.get("risk_level", ""), row.get("risk_score", ""),
            row.get("reason", ""), row.get("source", ""),
            "生效" if row.get("status") == 1 else "已移出",
        ])
    from fastapi.responses import PlainTextResponse
    return PlainTextResponse(
        content="\ufeff" + output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="blacklist.csv"'},
    )


async def _dev_audit_noop(request: Request, operation_type: str, operation_name: str) -> None:
    if _use_dev_store():
        return
    db = get_db()
    async with db._session_factory() as session:
        await _audit(session, request, operation_type, operation_name)


# ── 白名单 ────────────────────────────────────────────────────────────

@router.get("/whitelist")
async def list_whitelist(
    request: Request,
    keyword: str | None = Query(default=None),
    source: str | None = Query(default=None),
    status: int | None = Query(default=None, ge=0, le=1),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100, alias="pageSize"),
    sort_by: str | None = Query(default=None, description="sampled_times/last_checked_at"),
    sortOrder: str = Query(default="desc", description="asc/desc"),
):
    if _use_dev_store():
        return _dev_store.list("whitelist", keyword, None, source, status, page, page_size)

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        query = select(Whitelist)
        if keyword:
            query = query.where(Whitelist.subject_name.like(f"%{keyword}%"))
        if source:
            query = query.where(Whitelist.source == source)
        # 默认只返回生效记录；显式传 status 才查对应状态（软删除数据保留可追溯）
        if status is not None:
            query = query.where(Whitelist.status == status)
        else:
            query = query.where(Whitelist.status == 1)
        total = (await session.execute(select(func.count()).select_from(query.subquery()))).scalar_one()
        sortable = {
            "sampled_times": Whitelist.sampled_times,
            "last_checked_at": Whitelist.last_checked_at,
        }
        sort_col = sortable.get(sort_by or "")
        if sort_col is not None:
            # MySQL 不支持 NULLS LAST，用 CASE 标志列实现空值排最后
            null_flag = case((sort_col.is_(None), 1), else_=0)
            if sortOrder == "desc":
                query = query.order_by(null_flag.asc(), sort_col.desc(), Whitelist.id.desc())
            else:
                query = query.order_by(null_flag.asc(), sort_col.asc(), Whitelist.id.desc())
        else:
            query = query.order_by(Whitelist.id.desc())
        rows = (await session.execute(
            query.offset((page - 1) * page_size).limit(page_size)
        )).scalars().all()
        return {
            "total": total,
            "data": [
                {
                    "id": r.id,
                    "subject_id": r.subject_id,
                    "subject_name": r.subject_name,
                    "subject_type": r.subject_type,
                    "weight": float(r.weight) if r.weight is not None else None,
                    "sampled_times": r.sampled_times,
                    "last_checked_at": r.last_checked_at.strftime("%Y-%m-%d %H:%M:%S") if r.last_checked_at else None,
                    "reason": r.reason,
                    "source": r.source,
                    "status": r.status,
                    "inner_code": r.inner_code,
                    "stock_code": r.stock_code,
                    "created_at": r.created_at.strftime("%Y-%m-%d %H:%M:%S") if r.created_at else None,
                }
                for r in rows
            ],
        }


@router.post("/whitelist")
async def create_whitelist(request: Request, payload: WhitelistPayload):
    username = _get_username(request)
    if _use_dev_store():
        row = _dev_store.create("whitelist", {**payload.model_dump(), "created_by": username, "updated_by": username})
        return {"success": True, "data": row}

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        existing = (await session.execute(
            select(Whitelist).where(
                Whitelist.subject_name == payload.subject_name, Whitelist.status == 1,
            )
        )).scalars().first()
        if existing:
            existing.weight = payload.weight
            existing.subject_id = payload.subject_id or existing.subject_id
            existing.subject_type = payload.subject_type
            existing.reason = payload.reason
            existing.source = payload.source
            existing.updated_by = username
            existing.updated_at = datetime.utcnow()
            row = existing
            created = False
        else:
            row = Whitelist(
                subject_id=payload.subject_id,
                subject_name=payload.subject_name,
                subject_type=payload.subject_type,
                weight=payload.weight,
                sampled_times=payload.sampled_times,
                reason=payload.reason,
                source=payload.source,
                status=payload.status,
                created_by=username,
                updated_by=username,
            )
            session.add(row)
            created = True
        await session.commit()
        await session.refresh(row)
        await _audit(
            session, request,
            operation_type="whitelist_create" if created else "whitelist_update",
            operation_name="新增白名单" if created else "更新白名单（同名合并）",
            resource_id=str(row.id),
            after_data={"subject_name": row.subject_name},
        )
        return {"success": True, "id": row.id, "created": created}


@router.put("/whitelist/{row_id}")
async def update_whitelist(request: Request, row_id: int, payload: WhitelistPayload):
    username = _get_username(request)
    if _use_dev_store():
        return {"success": True, "data": _dev_store.update("whitelist", row_id, {**payload.model_dump(), "updated_by": username})}

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        row = (await session.execute(select(Whitelist).where(Whitelist.id == row_id))).scalars().first()
        if not row:
            raise HTTPException(status_code=404, detail="记录不存在")
        row.subject_name = payload.subject_name
        row.subject_id = payload.subject_id
        row.subject_type = payload.subject_type
        row.weight = payload.weight
        row.sampled_times = payload.sampled_times
        row.reason = payload.reason
        row.source = payload.source
        row.status = payload.status
        row.updated_by = username
        row.updated_at = datetime.utcnow()
        await session.commit()
        await _audit(session, request, "whitelist_update", "修改白名单", str(row_id))
        return {"success": True, "id": row.id}


@router.delete("/whitelist/{row_id}")
async def delete_whitelist(request: Request, row_id: int):
    username = _get_username(request)
    if _use_dev_store():
        _dev_store.delete("whitelist", row_id)
        return {"success": True}

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        row = (await session.execute(select(Whitelist).where(Whitelist.id == row_id))).scalars().first()
        if not row:
            raise HTTPException(status_code=404, detail="记录不存在")
        row.status = 0
        row.updated_by = username
        row.updated_at = datetime.utcnow()
        await session.commit()
        await _audit(session, request, "whitelist_delete", "移出白名单", str(row_id))
        return {"success": True}


# ── 白名单主体详情（工商基础 / 上市信息 / 股东信息，P5-1 导入数据）──────
#
# 关联键优先级：inner_code（企业内码）→ subject_name（名称兜底）。
# 三张 wl_* 表由 modules.governance.list_import.service 全量刷新导入，
# 手动录入的白名单主体通常无内码，按名称兜底；两者都无则返回空态。

@router.get("/whitelist/{row_id}/detail")
async def whitelist_detail(request: Request, row_id: int,
                           page_size: int = Query(default=20, ge=1, le=200, alias="pageSize")):
    """白名单主体详情：工商基础（1:1）+ 上市信息（1:N，可多证券）+ 股东首屏（1:N 分页）。"""
    if _use_dev_store():
        return {"success": False, "error": "MySQL 未配置，主体详情不可用"}

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        row = (await session.execute(
            select(Whitelist).where(Whitelist.id == row_id)
        )).scalars().first()
        if not row:
            raise HTTPException(status_code=404, detail="记录不存在")

        # 工商基础信息：内码优先，名称兜底
        basic: WlCompanyBasic | None = (await session.execute(
            _wl_basic_scope(select(WlCompanyBasic), row.inner_code, row.subject_name)
            .order_by(WlCompanyBasic.id.asc())
        )).scalars().first()

        # 上市信息：同一企业可能多只证券 → 列表返回（按证券去重 + 限量）
        listings_raw = (await session.execute(
            _wl_listing_scope(select(WlListingInfo), row.inner_code, row.subject_name, row.stock_code)
            .order_by(WlListingInfo.id.asc())
        )).scalars().all()
        listings, listings_total = _dedupe_listings(list(listings_raw))

        # 股东信息：只回首屏 + 总数（股东表单表可达 25 万行，必须分页）
        sh_query = _wl_shareholder_scope(select(WlShareholder), row.inner_code, row.subject_name)
        sh_total = (await session.execute(
            select(func.count()).select_from(sh_query.subquery())
        )).scalar_one()
        shareholders = (await session.execute(
            sh_query.order_by(WlShareholder.id.asc()).limit(page_size)
        )).scalars().all()

        await _audit(
            session, request,
            operation_type="whitelist_detail_view",
            operation_name="查看白名单主体详情",
            resource_id=str(row.id),
            after_data={"subject_name": row.subject_name, "inner_code": row.inner_code},
        )
        return {
            "success": True,
            "whitelist": {
                "id": row.id,
                "subject_name": row.subject_name,
                "subject_type": row.subject_type,
                "inner_code": row.inner_code,
                "stock_code": row.stock_code,
                "weight": float(row.weight) if row.weight is not None else None,
                "sampled_times": row.sampled_times,
                "last_checked_at": row.last_checked_at.strftime("%Y-%m-%d %H:%M:%S") if row.last_checked_at else None,
                "reason": row.reason,
                "source": row.source,
                "status": row.status,
            },
            "basic": _wl_basic_payload(basic) if basic else None,
            "listings": [_wl_listing_payload(x) for x in listings],
            "listings_total": listings_total,
            "shareholders": {
                "total": sh_total,
                "page": 1,
                "pageSize": page_size,
                "items": [_wl_shareholder_payload(x) for x in shareholders],
            },
        }


@router.get("/whitelist/{row_id}/shareholders")
async def whitelist_shareholders(
    request: Request,
    row_id: int,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=200, alias="pageSize"),
):
    """白名单主体股东信息分页（详情抽屉翻页用）。"""
    if _use_dev_store():
        return {"success": False, "error": "MySQL 未配置，主体详情不可用"}

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        row = (await session.execute(
            select(Whitelist).where(Whitelist.id == row_id)
        )).scalars().first()
        if not row:
            raise HTTPException(status_code=404, detail="记录不存在")

        sh_query = _wl_shareholder_scope(select(WlShareholder), row.inner_code, row.subject_name)
        total = (await session.execute(
            select(func.count()).select_from(sh_query.subquery())
        )).scalar_one()
        rows = (await session.execute(
            sh_query.order_by(WlShareholder.id.asc())
            .offset((page - 1) * page_size).limit(page_size)
        )).scalars().all()
        return {
            "success": True,
            "total": total,
            "page": page,
            "pageSize": page_size,
            "items": [_wl_shareholder_payload(x) for x in rows],
        }


def _parse_whitelist_rows(content: bytes) -> list[tuple]:
    """同步解析白名单 Excel（在线程池中执行）：返回首行为表头的行列表。"""
    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    ws = wb.worksheets[0]
    rows = [r for r in ws.iter_rows(values_only=True)]
    wb.close()
    return rows


@router.post("/whitelist/import")
async def import_whitelist_excel_upload(
    request: Request,
    file: UploadFile = File(..., description="白名单 Excel（.xlsx）"),
):
    """白名单 Excel 批量导入（学习黑名单导入模式）：模板下载 → 上传 → 逐行校验 → UPSERT → 结果报告 + 审计。"""
    if _use_dev_store():
        return {"success": False, "error": "MySQL 未配置，导入能力不可用"}
    if not (file.filename or "").lower().endswith(".xlsx"):
        raise HTTPException(status_code=400, detail="仅支持 .xlsx 文件")

    content = await file.read()
    try:
        rows_list = await asyncio.to_thread(_parse_whitelist_rows, content)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Excel 解析失败：{exc}")
    if not rows_list:
        raise HTTPException(status_code=400, detail="Excel 为空")
    header_row = rows_list[0]
    rows_iter = iter(rows_list[1:])

    # ── 表头映射（容错别名）──────────────────────────────────────────
    ALIASES: dict[str, list[str]] = {
        "subject_name": ["主体名称", "企业名称", "公司名称", "主体", "名称"],
        "subject_type": ["主体类型", "类型"],
        "weight": ["权重", "风险权重", "抽样权重", "PPS权重"],
        "reason": ["纳入原因", "原因", "说明"],
        "source": ["来源"],
    }
    col_map: dict[str, int] = {}
    for idx, head in enumerate(header_row):
        if head is None:
            continue
        name = str(head).strip().rstrip('*').strip()
        for field, aliases in ALIASES.items():
            if name in aliases and field not in col_map:
                col_map[field] = idx
                break
    if "subject_name" not in col_map:
        raise HTTPException(status_code=400, detail="缺少必填列「主体名称」")

    def cell(row: tuple, field: str) -> Any:
        idx = col_map.get(field)
        if idx is None or idx >= len(row):
            return None
        val = row[idx]
        if val is None:
            return None
        if isinstance(val, str):
            val = val.strip()
            if not val:
                return None
        return val

    total = 0
    inserted = 0
    updated = 0
    failed = 0
    duplicates = 0
    errors: list[dict[str, Any]] = []

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        existing = (await session.execute(select(Whitelist))).scalars().all()
        by_name: dict[str, Whitelist] = {}
        for r in existing:
            key = (r.subject_name or "").strip()
            if key:
                by_name.setdefault(key, r)

        # 第一阶段：逐行解析校验，文件内同名行合并（后出现覆盖先出现）
        file_rows: dict[str, dict[str, Any]] = {}
        for line_no, row in enumerate(rows_iter, start=2):
            if row is None or all(v is None or str(v).strip() == "" for v in row):
                continue
            total += 1
            name_raw = cell(row, "subject_name")
            if not name_raw:
                failed += 1
                errors.append({"row": line_no, "reason": "主体名称为空"})
                continue
            name = str(name_raw)[:255]
            if name in file_rows:
                duplicates += 1
            weight_raw = cell(row, "weight")
            if weight_raw is None or str(weight_raw).strip() == "":
                weight = 0.5  # 缺省权重
            else:
                try:
                    weight = float(weight_raw)
                except (TypeError, ValueError):
                    failed += 1
                    errors.append({"row": line_no, "reason": f"权重非法：{weight_raw!r}"})
                    continue
                if weight < 0 or weight > 1:
                    failed += 1
                    errors.append({"row": line_no, "reason": f"权重越界：{weight}（须为 0-1）"})
                    continue
            s_type_raw = cell(row, "subject_type")
            s_type = str(s_type_raw).upper() if s_type_raw else "COMPANY"
            if s_type not in ("COMPANY", "PERSON", "EVENT"):
                s_type = "COMPANY"
            reason = str(cell(row, "reason"))[:500] if cell(row, "reason") else None
            source = str(cell(row, "source"))[:32] if cell(row, "source") else "import"
            file_rows[name] = {
                "name": name, "s_type": s_type, "weight": weight,
                "reason": reason, "source": source,
            }

        # 第二阶段：按主体名称 UPSERT（文件内已去重，软删除记录恢复生效）
        for name, data in file_rows.items():
            row_obj = by_name.get(name)
            if row_obj is not None:
                row_obj.subject_type = data["s_type"]
                row_obj.weight = data["weight"]
                row_obj.reason = data["reason"]
                row_obj.source = data["source"]
                row_obj.status = 1
                row_obj.updated_by = _get_username(request)
                row_obj.updated_at = datetime.utcnow()
                updated += 1
            else:
                session.add(Whitelist(
                    subject_name=data["name"],
                    subject_type=data["s_type"],
                    weight=data["weight"],
                    sampled_times=0,
                    reason=data["reason"],
                    source=data["source"],
                    status=1,
                    created_by=_get_username(request),
                ))
                inserted += 1
        await session.commit()
        await _audit(
            session, request,
            operation_type="whitelist_excel_import",
            operation_name="白名单 Excel 批量导入",
            resource_id=file.filename,
            after_data={
                "total": total, "inserted": inserted, "updated": updated,
                "failed": failed, "duplicates": duplicates,
            },
        )

    return {
        "success": True,
        "total": total,
        "inserted": inserted,
        "updated": updated,
        "failed": failed,
        "duplicates": duplicates,
        "errors": errors,
    }


@router.get("/whitelist/import-template")
async def whitelist_import_template():
    """生成白名单批量导入 Excel 模板（Sheet1 白名单 + Sheet2 填写说明）。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "白名单"
    headers = ["主体名称*", "主体类型", "权重", "纳入原因", "来源"]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = openpyxl.styles.Font(bold=True)
        cell.fill = openpyxl.styles.PatternFill("solid", fgColor="E2EFDA")
    ws.append(["某某股份有限公司", "COMPANY", 0.5, "低风险优质主体", "import"])
    ws.append(["某某科技公司", "COMPANY", "", "抽样豁免对象", ""])
    widths = [30, 14, 12, 40, 16]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = w

    ws2 = wb.create_sheet("填写说明")
    notes = [
        ["字段", "必填", "说明"],
        ["主体名称", "√", "唯一匹配键；与已有记录同名时更新该记录（并恢复为生效）"],
        ["主体类型", "", "COMPANY（企业）/ PERSON（个人）/ EVENT（事件）；缺省 COMPANY"],
        ["权重", "", "0-1 小数（PPS 风险加权）；缺省 0.5；超出范围该行计入失败"],
        ["纳入原因", "", "≤500 字"],
        ["来源", "", "缺省 import"],
        ["", "", ""],
        ["提示", "", "错误行不会中断导入；文件内同名行合并（以最后一条为准）；导入结果会返回每行失败原因"],
    ]
    for row in notes:
        ws2.append(row)
    for cell in ws2[1]:
        cell.font = openpyxl.styles.Font(bold=True)
    ws2.column_dimensions["A"].width = 12
    ws2.column_dimensions["B"].width = 8
    ws2.column_dimensions["C"].width = 70

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="whitelist_import_template.xlsx"'},
    )


@router.post("/whitelist/import-excel")
async def import_whitelist_excel(
    request: Request,
    payload: schemas.ImportWhitelistExcelRequest,
):
    """P5-2：从 workspace data/ 目录导入三张上市公司 Excel（全量刷新对应表）。"""
    if _use_dev_store():
        return {"success": False, "error": "MySQL 未配置，导入能力不可用"}

    from modules.governance.list_import import service as import_service

    db = get_db()
    async with db._session_factory() as session:
        await _ensure_tables(session)
        kind = payload.file_type
        if kind == "basic":
            result = await import_service.import_company_basic(session)
        elif kind == "shareholder":
            result = await import_service.import_shareholder(session)
        elif kind == "listing":
            result = await import_service.import_listing_info(session)
        else:
            raise HTTPException(status_code=400, detail=f"未知文件类型：{kind}（basic/shareholder/listing）")
        if result.get("success"):
            await _audit(
                session, request,
                operation_type="whitelist_excel_import",
                operation_name="白名单 Excel 导入",
                resource_id=payload.file_type,
                after_data={"rows": result.get("rows", 0)},
            )
        return result


@router.get("/whitelist/export")
async def export_whitelist(
    request: Request,
    keyword: str | None = Query(default=None),
):
    if _use_dev_store():
        data = _dev_store.list("whitelist", keyword, None, None, None, 1, 10000)["data"]
    else:
        db = get_db()
        async with db._session_factory() as session:
            await _ensure_tables(session)
            query = select(Whitelist)
            if keyword:
                query = query.where(Whitelist.subject_name.like(f"%{keyword}%"))
            rows = (await session.execute(query.order_by(Whitelist.id.desc()))).scalars().all()
            data = [
                {
                    "subject_name": r.subject_name,
                    "subject_type": r.subject_type,
                    "weight": float(r.weight) if r.weight is not None else None,
                    "sampled_times": r.sampled_times,
                    "last_checked_at": r.last_checked_at.strftime("%Y-%m-%d") if r.last_checked_at else None,
                    "reason": r.reason,
                    "source": r.source,
                    "status": r.status,
                }
                for r in rows
            ]
    await _dev_audit_noop(request, "whitelist_export", "导出白名单")
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["主体名称", "主体类型", "权重", "历史抽查次数", "最近检查", "原因", "来源", "状态"])
    for row in data:
        writer.writerow([
            row.get("subject_name", ""), row.get("subject_type", ""),
            row.get("weight", ""), row.get("sampled_times", ""),
            row.get("last_checked_at", ""), row.get("reason", ""),
            row.get("source", ""), "生效" if row.get("status") == 1 else "已移出",
        ])
    from fastapi.responses import PlainTextResponse
    return PlainTextResponse(
        content="\ufeff" + output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="whitelist.csv"'},
    )
