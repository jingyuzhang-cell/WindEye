# -*- coding: UTF-8 -*-
"""交易所风险事件公告爬虫适配器 — 服务化收编事理知识图谱（EKG）风险特征层爬虫.

事理知识图谱页 /knowledge-graph/build 的「风险特征层」复用 RiskEventPage，
后端走 OLD /api/v1/crawl 栈：data_collection.scrapers.risk_event_scraper.
run_risk_event_scraper，按交易所来源（sse/szse/bse/csrc）分发到 4 个
**Selenium 浏览器化**子爬虫（Edge 优先 + 反检测 + szse DNS 覆盖），
实测可绕过巨潮 403 式站点级反爬。

本适配器把 EKG 爬虫接入数据集采集栈（DatasetCrawlService），职责三件：

1. 调 ``run_risk_event_scraper(config)``（不改动 EKG 源码）；
2. EKG 子爬虫的 ``run()`` **硬编码** save_dir = DATA_DIR/risk_events/{source}
   （忽略 config["save_dir"]），故本适配器把 EKG 产物 **复制** 到数据集
   save_dir（``backend/data/dataset_sources/risk_event/``），使文件管理页与
   指令流水线 SourceSelectCard 可见可选。复制而非移动，避免扰动 EKG 页
   自有数据目录；
3. 归一返回 dict 到数据集契约（files_downloaded / matched_files /
   existing_files_skipped / failed / cancelled / error / save_dir / files /
   mode），供 DatasetCrawlService._scrape_stage 转 SSE 事件。

progress_callback 载荷约定（与 cninfo/sina/invest 对齐）：
- ``{"file": {"fileName","filePath","sizeBytes","isExisting"}}`` → 文件事件
- 其它形态 → 进度事件（EKG 子爬虫目前仅发文件事件，不发 page 进度）
"""

from __future__ import annotations

import logging
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

from data_collection.scrapers.risk_event_scraper import (
    DATA_DIR,
    SOURCE_LABELS,
    run_risk_event_scraper,
)
from data_collection.scrapers.utils import is_valid_pdf

logger = logging.getLogger(__name__)

# 来源名 → 中文标签（子阶段展示与前端下拉用）；与 EKG SOURCE_LABELS 同构
RISK_EVENT_SOURCE_LABELS: Dict[str, str] = SOURCE_LABELS

# 默认采集的交易所来源（与 EKG RiskEventCrawlRequest 默认一致，不含 csrc）
DEFAULT_SOURCES: List[str] = ["sse", "szse", "bse"]

# 所有可选来源（前端下拉 + build_stages 默认）
ALL_SOURCES: List[str] = ["sse", "szse", "bse", "csrc"]


def list_risk_event_sources() -> List[Dict[str, object]]:
    """列出可选的交易所风险事件来源（供前端下拉）。"""
    return [
        {"name": s, "label": RISK_EVENT_SOURCE_LABELS.get(s, s)}
        for s in ALL_SOURCES
    ]


def run_risk_event_exchange_scraper(config: dict) -> dict:
    """服务化入口：按 config 执行交易所风险事件公告采集。

    config 键（由 DatasetCrawlService._scrape_stage 注入）：
        source: str             交易所来源 sse|szse|bse|csrc（= 子阶段 stage）
        save_dir: str|Path      数据集保存目录（dataset_sources/risk_event/）
        max_pages: int          每来源最大页数（默认 5）
        date_start/date_end: str YYYY-MM-DD（可空 = 不限日期）
        keywords: list[str]     可选证券代码/简称过滤（空 = 全部）
        headless: bool          浏览器无头模式（默认 True）
        _cancel_event / progress_callback  同其它爬虫

    返回键与 cninfo/sina/invest 对齐。
    """
    dataset_save_dir = Path(config.get("save_dir") or (Path.cwd() / "risk_event_data"))
    dataset_save_dir.mkdir(parents=True, exist_ok=True)
    source = str(config.get("source") or "sse").lower()
    progress_callback: Optional[Callable] = config.get("progress_callback")

    # 本轮通过回调已复制到 dataset 目录的文件名（用于终末计数区分
    # "本轮新复制" 与 "本轮之前已在 dataset 目录"）
    copied_this_run: set[str] = set()

    def _wrap_callback(payload: dict) -> None:
        """EKG 文件事件 → 即时复制到 dataset 目录 → 转发带 dataset 路径的事件。

        EKG _report_progress 仅在新下载成功时触发（已存在文件不发事件），
        故此处复制的是本轮新下载的 PDF，实现实时文件流上屏 + 路径归一。
        """
        if progress_callback is None:
            return
        f = payload.get("file")
        if not f:
            # 非 file 载荷（如未来 EKG 增发进度事件）原样透传
            try:
                progress_callback(payload)
            except Exception:
                pass
            return
        src = Path(str(f.get("filePath", "")))
        if not src.is_file():
            return
        dst = dataset_save_dir / src.name
        pre_existing = dst.exists() and is_valid_pdf(str(dst))
        if not pre_existing:
            try:
                shutil.copy2(src, dst)
                copied_this_run.add(src.name)
            except OSError as exc:
                logger.warning("复制 EKG 产物 %s -> %s 失败: %s", src, dst, exc)
                return
        try:
            progress_callback({
                "file": {
                    "fileName": dst.name,
                    "filePath": str(dst.resolve()),
                    "sizeBytes": dst.stat().st_size if dst.exists() else 0,
                    "isExisting": pre_existing,
                },
            })
        except Exception:
            logger.debug("risk_event_exchange progress forward failed", exc_info=True)

    # ── 构造 EKG run_config（不传 save_dir，EKG 子爬虫硬编码忽略它）──
    run_config: dict = {
        "source": source,
        "max_pages": int(config.get("max_pages", 5) or 5),
        "max_files": 0,  # 不限下载数（由 max_pages 控制规模）
        "date_start": config.get("date_start") or "",
        "date_end": config.get("date_end") or "",
        "keywords": [k for k in (config.get("keywords") or []) if str(k).strip()],
        "headless": bool(config.get("headless", True)),
        "progress_callback": _wrap_callback,
        "_cancel_event": config.get("_cancel_event"),
    }

    error: Optional[str] = None
    cancelled = False
    try:
        legacy = run_risk_event_scraper(run_config)
    except Exception as exc:  # noqa: BLE001 — 子爬虫任何异常都转为 failed
        logger.exception("EKG risk_event scraper source=%s failed", source)
        legacy = {
            "files": [],
            "files_downloaded": 0,
            "matched_files": 0,
            "existing_files_skipped": 0,
            "save_dir": os.path.join(DATA_DIR, "risk_events", source),
        }
        error = str(exc)

    matched = int(legacy.get("matched_files", 0) or 0)
    src_dir = legacy.get("save_dir") or os.path.join(DATA_DIR, "risk_events", source)

    # ── 终末安全复制：EKG src_dir 里所有有效 PDF 都确保在 dataset 目录有一份 ──
    files_out: List[Dict] = []
    downloaded_count = 0
    existing_count = 0

    if os.path.isdir(src_dir):
        for name in sorted(os.listdir(src_dir)):
            src_path = os.path.join(src_dir, name)
            if not is_valid_pdf(src_path):
                continue
            dst = dataset_save_dir / name
            if name in copied_this_run:
                # 回调阶段已复制（本轮新下载）—— dst 已存在
                is_existing = False
                downloaded_count += 1
            elif dst.exists() and is_valid_pdf(str(dst)):
                # 本轮之前已在 dataset 目录
                is_existing = True
                existing_count += 1
            else:
                # EKG src 有但 dataset 目录还没有（如 EKG 之前轮次的存量）
                try:
                    shutil.copy2(src_path, dst)
                    is_existing = False
                    downloaded_count += 1
                except OSError as exc:
                    logger.warning("终末复制 %s 失败: %s", name, exc)
                    continue
            try:
                size = dst.stat().st_size
            except OSError:
                size = 0
            files_out.append({
                "fileName": dst.name,
                "filePath": str(dst.resolve()),
                "sizeBytes": size,
                "collectedAt": datetime.now(timezone.utc).isoformat(),
                "isExisting": is_existing,
            })
    else:
        logger.warning("EKG 产物目录不存在: %s", src_dir)

    return {
        "files_downloaded": downloaded_count,
        "matched_files": matched,
        "existing_files_skipped": existing_count,
        "failed": 0,
        "cancelled": cancelled,
        "error": error,
        "save_dir": str(dataset_save_dir.resolve()),
        "files": files_out,
        "mode": f"risk_event_exchange:{source}",
    }
