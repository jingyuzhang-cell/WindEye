"""白名单 Excel 导入（P5-2）。

数据源：workspace data/ 目录下的三张上市公司数据 xlsx：
  - 工商基础信息_上市公司.xlsx → wl_company_basic（并同步 whitelist）
  - 股东信息_上市公司.xlsx     → wl_shareholder
  - 上市信息_上市公司.xlsx     → wl_listing_info

设计要点：
  - 按实际表头做字段映射，未映射列全部进 extra_json（不丢数据）
  - 分批写入（BATCH=2000），支持 25 万行股东数据
  - 重复导入按唯一键先清后写（全量刷新该表）
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from db.models import (
    Whitelist,
    WlCompanyBasic,
    WlListingInfo,
    WlShareholder,
)

BATCH_SIZE = 2000

DATA_DIR = Path(__file__).resolve().parents[4] / "data"

FILE_NAMES = {
    "basic": "工商基础信息_上市公司.xlsx",
    "shareholder": "股东信息_上市公司.xlsx",
    "listing": "上市信息_上市公司.xlsx",
}

# 实际表头 → 模型字段
BASIC_MAP = {
    "企业名称": "subject_name",
    "企业内码": "inner_code",
    "中证企业号": "csrc_code",
    "企业简称": "short_name",
    "法定代表人": "legal_person",
    "成立日期": "establish_date",
    "注册资本": "reg_capital",
    "注册地址": "reg_address",
    "统一社会信用代码": "credit_code",
    "公司状态": "company_status",
    "主营业务": "main_business",
}

SHAREHOLDER_MAP = {
    "企业内码": "inner_code",
    "股东名称": "holder_name",
    "股东类型": "holder_type",
    "报告时间": "report_date",
    "认缴出资比例": "subscribe_ratio",
    "认缴出资金额(万元)": "subscribe_amount",
    "实缴出资金额(万元)": "paid_amount",
}

LISTING_MAP = {
    "证券全称": "subject_name",
    "证券代码": "stock_code",
    "证券简称": "stock_short_name",
    "交易市场": "exchange",
    "上市状态": "list_status",
    "上市日期": "list_date",
    "企业内码": "inner_code",
}


def _load_xlsx_rows(path: Path) -> tuple[list[str], list[dict[str, Any]]]:
    import openpyxl  # noqa: WPS433（按需导入，避免启动开销）

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    ws = wb.active
    rows = ws.iter_rows(values_only=True)
    headers = [str(h).strip() if h is not None else "" for h in next(rows)]
    records: list[dict[str, Any]] = []
    for raw in rows:
        if raw is None or all(v is None for v in raw):
            continue
        records.append({headers[i]: raw[i] for i in range(len(headers))})
    wb.close()
    return headers, records


def _map_row(raw: dict[str, Any], mapping: dict[str, str]) -> tuple[dict[str, Any], dict[str, Any]]:
    row: dict[str, Any] = {}
    extra: dict[str, Any] = {}
    for header, value in raw.items():
        if not header:
            continue
        field = mapping.get(header)
        if field is None:
            extra[header] = value
            continue
        if isinstance(value, float):
            # 整数浮点（如企业内码 472740.0）归一为整数字符串，去掉 ".0" 后缀
            value = int(value) if value == int(value) else round(value, 6)
        text = str(value).strip() if value is not None else None
        # 文本型数值（Excel 文本单元格 "472740.0"）同样去 ".0"，保持内码格式一致
        if text is not None and text.endswith(".0") and text[:-2].isdigit():
            text = text[:-2]
        # 超长字符串截断保护（所有 VARCHAR 列均 ≤ 255）
        if text is not None and len(text) > 250:
            text = text[:250]
        row[field] = text
    return row, extra


def _j(extra: dict[str, Any]) -> str | None:
    return json.dumps(extra, ensure_ascii=False, default=str) if extra else None


async def _clear_table(session: AsyncSession, model: Any) -> int:
    result = await session.execute(delete(model))
    await session.commit()
    return result.rowcount or 0


async def _build_inner_name_map(session: AsyncSession) -> dict[str, str]:
    """企业内码 → 企业名称（由 wl_company_basic 提供）。"""
    rows = (await session.execute(
        select(WlCompanyBasic.inner_code, WlCompanyBasic.subject_name)
    )).all()
    return {r[0]: r[1] for r in rows if r[0]}


async def _sync_whitelist(session: AsyncSession, companies: dict[str, str]) -> tuple[int, int]:
    """把上市公司幂等同步到 whitelist（企业内码 → 企业名称）。

    - 优先按 inner_code 匹配已存在记录，其次按 subject_name 兜底；
    - 软删除记录恢复为生效；缺失的 inner_code 回填；
    - 缺失的企业新建（source=import，初始权重 0.5）。
    返回 (新建数, 恢复数)。
    """
    if not companies:
        return 0, 0
    inner_codes = list(companies.keys())
    names = list(set(companies.values()))

    existing_by_inner: dict[str, Whitelist] = {}
    for r in (await session.execute(
        select(Whitelist).where(Whitelist.inner_code.in_(inner_codes))
    )).scalars().all():
        existing_by_inner.setdefault(r.inner_code, r)

    existing_by_name: dict[str, Whitelist] = {}
    for r in (await session.execute(
        select(Whitelist).where(Whitelist.subject_name.in_(names))
    )).scalars().all():
        existing_by_name.setdefault(r.subject_name, r)

    created = 0
    restored = 0
    batch: list[Whitelist] = []
    for inner, name in companies.items():
        row = existing_by_inner.get(inner) or existing_by_name.get(name)
        if row is not None:
            if row.status != 1:
                row.status = 1
                row.reason = "上市公司数据导入"
                restored += 1
            if inner and not row.inner_code:
                row.inner_code = inner
        else:
            batch.append(Whitelist(
                subject_name=name, inner_code=inner, subject_type="COMPANY",
                weight=0.5, source="import", reason="上市公司数据导入",
            ))
            created += 1
    if batch:
        session.add_all(batch)
    await session.commit()
    return created, restored


async def import_company_basic(session: AsyncSession) -> dict[str, Any]:
    path = DATA_DIR / FILE_NAMES["basic"]
    if not path.is_file():
        return {"success": False, "error": f"数据文件不存在：{path}"}
    headers, records = await asyncio.to_thread(_load_xlsx_rows, path)
    await _clear_table(session, WlCompanyBasic)

    total = 0
    skipped = 0
    batch: list[WlCompanyBasic] = []
    companies: dict[str, str] = {}  # 企业内码 → 企业名称
    name_only: set[str] = set()  # 无内码的公司（极少数，按名称兜底同步）
    # 去重键：统一社会信用代码 → 企业内码 → 企业名称（后出现覆盖先出现）
    dedup: dict[tuple, WlCompanyBasic] = {}
    order: list[tuple] = []
    for rec in records:
        row, extra = _map_row(rec, BASIC_MAP)
        name = row.get("subject_name")
        if not name:
            skipped += 1
            continue
        credit = row.get("credit_code") or None
        inner = row.get("inner_code") or None
        key = ("credit", credit) if credit else (("inner", inner) if inner else ("name", name))
        obj = WlCompanyBasic(**row, extra_json=_j(extra), source_file=path.name)
        if key in dedup:
            skipped += 1  # 源文件内重复行
        else:
            order.append(key)
        dedup[key] = obj
    for key in order:
        obj = dedup[key]
        if obj.inner_code:
            companies[obj.inner_code] = obj.subject_name
        else:
            name_only.add(obj.subject_name)
        batch.append(obj)
        total += 1
        if len(batch) >= BATCH_SIZE:
            session.add_all(batch)
            await session.commit()
            batch = []
    if batch:
        session.add_all(batch)
        await session.commit()

    # 同步 whitelist（source=import，初始权重 0.5）；软删除记录恢复为生效
    created, restored = await _sync_whitelist(session, companies)
    for n in name_only:
        exists = await session.scalar(select(Whitelist).where(Whitelist.subject_name == n))
        if exists is None:
            session.add(Whitelist(subject_name=n, subject_type="COMPANY", weight=0.5,
                                  source="import", reason="上市公司数据导入"))
            created += 1
    if name_only:
        await session.commit()
    return {"success": True, "rows": total, "skipped_duplicates": skipped,
            "whitelist_synced": created, "whitelist_restored": restored}


async def import_shareholder(session: AsyncSession) -> dict[str, Any]:
    path = DATA_DIR / FILE_NAMES["shareholder"]
    if not path.is_file():
        return {"success": False, "error": f"数据文件不存在：{path}"}
    name_map = await _build_inner_name_map(session)
    headers, records = await asyncio.to_thread(_load_xlsx_rows, path)
    await _clear_table(session, WlShareholder)

    total = 0
    skipped = 0
    batch: list[WlShareholder] = []
    # 去重键：企业内码 + 股东名称 + 报告时间（同一股东同一报告期只保留一条）
    dedup: dict[tuple, WlShareholder] = {}
    order: list[tuple] = []
    for rec in records:
        row, extra = _map_row(rec, SHAREHOLDER_MAP)
        inner = row.get("inner_code") or ""
        row["subject_name"] = name_map.get(inner) or inner or "UNKNOWN"
        key = (inner or "", row.get("holder_name") or "", row.get("report_date") or "")
        obj = WlShareholder(**row, extra_json=_j(extra), source_file=path.name)
        if key in dedup:
            skipped += 1
        else:
            order.append(key)
        dedup[key] = obj
    for key in order:
        batch.append(dedup[key])
        total += 1
        if len(batch) >= BATCH_SIZE:
            session.add_all(batch)
            await session.commit()
            batch = []
    if batch:
        session.add_all(batch)
        await session.commit()
    return {"success": True, "rows": total, "skipped_duplicates": skipped}


async def import_listing_info(session: AsyncSession) -> dict[str, Any]:
    path = DATA_DIR / FILE_NAMES["listing"]
    if not path.is_file():
        return {"success": False, "error": f"数据文件不存在：{path}"}
    name_map = await _build_inner_name_map(session)
    headers, records = await asyncio.to_thread(_load_xlsx_rows, path)
    await _clear_table(session, WlListingInfo)

    total = 0
    skipped = 0
    batch: list[WlListingInfo] = []
    companies: dict[str, str] = {}  # 企业内码 → 企业名称（用于 whitelist 同步）
    # 去重键：证券代码 + 证券全称（同一证券在源文件中的重复行只保留一条）
    dedup: dict[tuple, WlListingInfo] = {}
    order: list[tuple] = []
    for rec in records:
        row, extra = _map_row(rec, LISTING_MAP)
        inner = row.get("inner_code") or ""
        company = name_map.get(inner)
        row["company_name"] = company or None
        # 证券全称优先，其次内码映射企业名
        row["subject_name"] = row.get("subject_name") or company or inner or "UNKNOWN"
        if inner and company:
            companies[inner] = company
        key = (row.get("stock_code") or "", row.get("subject_name") or "")
        obj = WlListingInfo(**row, extra_json=_j(extra), source_file=path.name)
        if key in dedup:
            skipped += 1
        else:
            order.append(key)
        dedup[key] = obj
    for key in order:
        batch.append(dedup[key])
        total += 1
        if len(batch) >= BATCH_SIZE:
            session.add_all(batch)
            await session.commit()
            batch = []
    if batch:
        session.add_all(batch)
        await session.commit()

    # 同步 whitelist：按企业内码把上市公司补入白名单（幂等）
    created, restored = await _sync_whitelist(session, companies)
    return {"success": True, "rows": total, "skipped_duplicates": skipped,
            "whitelist_synced": created, "whitelist_restored": restored}
