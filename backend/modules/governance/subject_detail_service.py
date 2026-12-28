"""主体详情通用查询服务。

黑名单 / 白名单 / 当前抽样样本库三处「点击主体查看详情」共用：
  - 关联键：inner_code（企业内码，兼容历史 "xxx.0"）→ subject_name（名称兜底）
  - 数据源：wl_company_basic（工商基础）/ wl_listing_info（上市信息）/ wl_shareholder（股东信息）
  - 源数据归一：日期去时间、状态码映射、上市信息按证券去重限量、股东分页

调用方只需提供主体标识，拿到结构化的 basic / listings / shareholders。
"""

from __future__ import annotations

import json
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import WlCompanyBasic, WlListingInfo, WlShareholder

# 上市信息展示上限（源表同一主体可能数百条证券快照，需去重限量）
LISTING_DISPLAY_LIMIT = 50
DEFAULT_SHAREHOLDER_PAGE_SIZE = 20

# 上市状态源数据状态码（源表 100% 为 0，含义为正常上市）
LIST_STATUS_LABELS: dict[str, str] = {"0": "正常上市", "1": "暂停上市", "2": "终止上市"}

# 股东类型源数据状态码（依据股东名称样本判定：1=个人 / 2=机构 / 3=基金 / 9=其他）
HOLDER_TYPE_LABELS: dict[str, str] = {"1": "个人", "2": "机构", "3": "基金", "9": "其他"}


# ── 字段归一 ──────────────────────────────────────────────────────────

def parse_extra(value: Any) -> dict[str, Any]:
    """extra_json / JSON 列归一（可能返回 dict、JSON 字符串或 None）。"""
    if not value:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def fmt_date(value: Any) -> Any:
    """日期归一：源数据 "2017-01-12 00:00:00" → "2017-01-12"。"""
    if not value:
        return value
    text = str(value).strip()
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return text[:10]
    return text


def fmt_status(value: Any, mapping: dict[str, str]) -> Any:
    """状态码归一："0.0" → 展示文案（无映射时返回去零后的原值）。"""
    if value is None or value == "":
        return None
    text = str(value).strip()
    if text.endswith(".0") and text[:-2].lstrip("-").isdigit():
        text = text[:-2]
    return mapping.get(text, text)


def inner_code_candidates(inner: str | None) -> list[str]:
    """内码匹配候选：兼容历史数据里 "241717.0" 与 "241717" 两种格式。"""
    text = (inner or "").strip()
    if not text:
        return []
    if text.endswith(".0"):
        return [text, text[:-2]]
    if text.isdigit():
        return [text, f"{text}.0"]
    return [text]


# ── 关联作用域 ────────────────────────────────────────────────────────

def basic_scope(query, inner_code: str | None, subject_name: str | None):
    """工商基础信息：内码（含 .0 兼容）优先，名称兜底。"""
    inners = inner_code_candidates(inner_code)
    name = (subject_name or "").strip()
    if inners:
        return query.where(WlCompanyBasic.inner_code.in_(inners))
    if name:
        return query.where(WlCompanyBasic.subject_name == name)
    return query.where(WlCompanyBasic.id == -1)


def listing_scope(query, inner_code: str | None, subject_name: str | None,
                  stock_code: str | None = None):
    """上市信息：内码优先，名称 / 证券代码兜底。"""
    inners = inner_code_candidates(inner_code)
    name = (subject_name or "").strip()
    if inners:
        return query.where(WlListingInfo.inner_code.in_(inners))
    if name:
        return query.where(WlListingInfo.company_name == name)
    if stock_code:
        return query.where(WlListingInfo.stock_code == stock_code)
    return query.where(WlListingInfo.id == -1)


def shareholder_scope(query, inner_code: str | None, subject_name: str | None):
    """股东信息：内码优先，名称（冗余列）兜底。"""
    inners = inner_code_candidates(inner_code)
    name = (subject_name or "").strip()
    if inners:
        return query.where(WlShareholder.inner_code.in_(inners))
    if name:
        return query.where(WlShareholder.subject_name == name)
    return query.where(WlShareholder.id == -1)


def dedupe_listings(rows: list[WlListingInfo],
                    limit: int = LISTING_DISPLAY_LIMIT) -> tuple[list[WlListingInfo], int]:
    """上市信息去重：同一证券（证券代码，其次证券全称）只保留一行，并限制展示条数。"""
    seen: set[str] = set()
    unique: list[WlListingInfo] = []
    for row in rows:
        key = (row.stock_code or "").strip() or (row.subject_name or "").strip()
        if not key or key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique[:limit], len(unique)


# ── 载荷序列化 ────────────────────────────────────────────────────────

def basic_payload(row: WlCompanyBasic) -> dict[str, Any]:
    return {
        "subject_name": row.subject_name,
        "inner_code": row.inner_code,
        "csrc_code": row.csrc_code,
        "short_name": row.short_name,
        "legal_person": row.legal_person,
        "establish_date": fmt_date(row.establish_date),
        "reg_capital": row.reg_capital,
        "reg_address": row.reg_address,
        "credit_code": row.credit_code,
        "company_status": row.company_status,
        "main_business": row.main_business,
        "source_file": row.source_file,
        "imported_at": row.imported_at.strftime("%Y-%m-%d %H:%M:%S") if row.imported_at else None,
        "extra": parse_extra(row.extra_json),
    }


def listing_payload(row: WlListingInfo) -> dict[str, Any]:
    return {
        "id": row.id,
        "subject_name": row.subject_name,
        "company_name": row.company_name,
        "stock_code": row.stock_code,
        "stock_short_name": row.stock_short_name,
        "exchange": row.exchange,
        "list_status": fmt_status(row.list_status, LIST_STATUS_LABELS),
        "list_status_raw": row.list_status,
        "list_date": fmt_date(row.list_date),
        "inner_code": row.inner_code,
        "source_file": row.source_file,
        "extra": parse_extra(row.extra_json),
    }


def shareholder_payload(row: WlShareholder) -> dict[str, Any]:
    return {
        "id": row.id,
        "holder_name": row.holder_name,
        "holder_type": fmt_status(row.holder_type, HOLDER_TYPE_LABELS),
        "holder_type_raw": row.holder_type,
        "report_date": fmt_date(row.report_date),
        "subscribe_ratio": row.subscribe_ratio,
        "subscribe_amount": row.subscribe_amount,
        "paid_amount": row.paid_amount,
        "inner_code": row.inner_code,
        "source_file": row.source_file,
        "extra": parse_extra(row.extra_json),
    }


# ── 组合查询 ──────────────────────────────────────────────────────────

async def collect_basic(session: AsyncSession, inner_code: str | None,
                        subject_name: str | None) -> WlCompanyBasic | None:
    return (await session.execute(
        basic_scope(select(WlCompanyBasic), inner_code, subject_name)
        .order_by(WlCompanyBasic.id.asc())
    )).scalars().first()


async def collect_listings(session: AsyncSession, inner_code: str | None,
                           subject_name: str | None,
                           stock_code: str | None = None) -> tuple[list[WlListingInfo], int]:
    rows = (await session.execute(
        listing_scope(select(WlListingInfo), inner_code, subject_name, stock_code)
        .order_by(WlListingInfo.id.asc())
    )).scalars().all()
    return dedupe_listings(list(rows))


async def collect_shareholders(session: AsyncSession, inner_code: str | None,
                               subject_name: str | None,
                               page: int = 1,
                               page_size: int = DEFAULT_SHAREHOLDER_PAGE_SIZE) -> dict[str, Any]:
    """股东分页查询（股东表可达 25 万行，必须带 LIMIT）。"""
    query = shareholder_scope(select(WlShareholder), inner_code, subject_name)
    total = (await session.execute(
        select(func.count()).select_from(query.subquery())
    )).scalar_one()
    rows = (await session.execute(
        query.order_by(WlShareholder.id.asc())
        .offset(max(0, (page - 1) * page_size)).limit(page_size)
    )).scalars().all()
    return {
        "total": total,
        "page": page,
        "pageSize": page_size,
        "items": [shareholder_payload(x) for x in rows],
    }


async def collect_subject_detail(
    session: AsyncSession,
    *,
    inner_code: str | None,
    subject_name: str | None,
    stock_code: str | None = None,
    page_size: int = DEFAULT_SHAREHOLDER_PAGE_SIZE,
) -> dict[str, Any]:
    """主体三表信息一站式查询：工商基础 + 上市信息（去重限量）+ 股东首屏。"""
    basic = await collect_basic(session, inner_code, subject_name)
    listings, listings_total = await collect_listings(session, inner_code, subject_name, stock_code)
    shareholders = await collect_shareholders(session, inner_code, subject_name, 1, page_size)
    return {
        "basic": basic_payload(basic) if basic else None,
        "listings": [listing_payload(x) for x in listings],
        "listings_total": listings_total,
        "shareholders": shareholders,
    }


# ── 内码解析（无内码主体：按白/黑名单或属性信用代码反查）───────────────

async def resolve_inner_code_by_name(session: AsyncSession, subject_name: str | None,
                                     attr_or_num: str | None = None) -> str | None:
    """按主体名/信用代码解析企业内码：wl_company_basic.credit_code 优先，其次名单表。"""
    name = (subject_name or "").strip()
    code = (attr_or_num or "").strip()
    if code:
        row = (await session.execute(
            select(WlCompanyBasic).where(WlCompanyBasic.credit_code == code)
        )).scalars().first()
        if row and row.inner_code:
            return row.inner_code
    if not name:
        return None
    basic = (await session.execute(
        select(WlCompanyBasic).where(WlCompanyBasic.subject_name == name)
    )).scalars().first()
    if basic and basic.inner_code:
        return basic.inner_code
    from db.models import Blacklist, Whitelist

    for model in (Whitelist, Blacklist):
        row = (await session.execute(
            select(model).where(model.subject_name == name)
        )).scalars().first()
        if row is not None and getattr(row, "inner_code", None):
            return row.inner_code
    return None
