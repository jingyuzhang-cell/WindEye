"""Collaborative Crawling Orchestrator.

Integrates 4 specialized modules for intelligent web crawling.
Yields SSE events for real-time progress streaming.
Supports 3 modes: QUICK (no LLM), COMPLEX (LLM parsing), TEMPLATE (predefined).
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import AsyncGenerator

from api.crawl_schemas import CrawlTaskRequest, DataType
from data_collection.agents.exception_agent import RetryHandler
from data_collection.agents.quality_agent import QualityAssessor
from data_collection.agents.requirement_agent import RequirementParser
from data_collection.agents.source_matching_agent import SourceMatcher
from data_collection.scrapers import SCRAPER_REGISTRY

logger = logging.getLogger(__name__)

CRAWL_TEMPLATES = {
    "litigation_events": {
        "id": "litigation_events",
        "label": "诉讼仲裁事件",
        "mode": "quick",
        "data_type": "risk_event",
        "sources": ["bse"],
        "keywords": ["诉讼", "仲裁", "纠纷"],
        "max_pages": 3,
    },
    "regulatory_violations": {
        "id": "regulatory_violations",
        "label": "违规处罚事件",
        "mode": "quick",
        "data_type": "risk_event",
        "sources": ["bse"],
        "keywords": ["违规", "处罚", "监管函", "警示函"],
        "max_pages": 5,
    },
    "financial_fraud": {
        "id": "financial_fraud",
        "label": "财务造假事件",
        "mode": "quick",
        "data_type": "risk_event",
        "sources": ["bse"],
        "keywords": ["财务造假", "信息披露违规", "虚增收入", "利润造假"],
        "max_pages": 5,
    },
    "executive_violations": {
        "id": "executive_violations",
        "label": "高管违规事件",
        "mode": "quick",
        "data_type": "risk_event",
        "sources": ["bse"],
        "keywords": ["高管", "违规", "减持", "内幕交易"],
        "max_pages": 5,
    },
    "financial_sentiment": {
        "id": "financial_sentiment",
        "label": "财经舆情",
        "mode": "quick",
        "data_type": "risk_sentiment",
        "sources": ["stockstar"],
        "max_pages": 10,
    },
}


class CrawlOrchestrator:
    """Orchestration for intelligent web crawling with SSE streaming."""

    def __init__(self):
        self.req_parser = RequirementParser()
        self.source_matcher = SourceMatcher()
        self.quality_assessor = QualityAssessor()
        self.retry_handler = RetryHandler()
        logger.info("CrawlOrchestrator initialized in REAL (Chrome/Edge WebDriver) mode")

    @staticmethod
    def get_templates() -> list[dict]:
        return [{"id": t["id"], "label": t["label"], "data_type": t.get("data_type")} for t in CRAWL_TEMPLATES.values()]

    async def execute(
        self, req: CrawlTaskRequest,
        cancel_event: asyncio.Event | None = None,
    ) -> AsyncGenerator[dict, None]:
        """Execute crawl pipeline, yielding SSE events."""
        task_id = f"crawl_{uuid.uuid4().hex[:12]}"
        started_at = datetime.now(timezone.utc).isoformat()
        loop = asyncio.get_running_loop()

        def _is_cancelled() -> bool:
            return cancel_event is not None and cancel_event.is_set()

        yield {"event": "start", "data": {"task_id": task_id, "mode": req.mode.value, "started_at": started_at, "target_files": req.max_files}}

        # Stage 1: Requirement Parsing
        await asyncio.sleep(0.3)
        yield {"event": "stage", "data": {"stage": "parsing", "progress": 5, "message": "需求解析中..."}}

        if req.mode.value == "quick":
            parsed = self.req_parser.parse_quick_mode(req)
            await asyncio.sleep(0.2)
        elif req.mode.value == "template":
            template = CRAWL_TEMPLATES.get(req.template_id, {})
            if not template:
                yield {"event": "error", "data": {"message": f"Unknown template: {req.template_id}"}}
                return
            template_req = CrawlTaskRequest(
                mode="quick",
                data_type=DataType(template.get("data_type", "risk_event")),
                sources=template.get("sources", []),
                keywords=template.get("keywords", []),
                date_start=req.date_start or template.get("date_start"),
                date_end=req.date_end or template.get("date_end"),
                max_pages=template.get("max_pages", 5),
                max_files=req.max_files if hasattr(req, 'max_files') else 0,
            )
            parsed = self.req_parser.parse_quick_mode(template_req)
            await asyncio.sleep(0.2)
        else:
            yield {"event": "stage", "data": {"stage": "parsing", "progress": 10, "message": "LLM解析自然语言需求..."}}
            try:
                parsed = await asyncio.to_thread(self.req_parser.parse_complex_mode, req.natural_language_query or "")
                parsed["mode"] = "complex"
                await asyncio.sleep(0.3)
            except Exception as e:
                yield {"event": "error", "data": {"message": f"NL parsing failed: {e}"}}
                return

        yield {"event": "stage", "data": {"stage": "parsing", "progress": 20, "message": f"解析完成: {json.dumps(parsed, ensure_ascii=False)}"}}

        # Stage 2: Data Source Matching
        await asyncio.sleep(0.3)
        yield {"event": "stage", "data": {"stage": "matching", "progress": 25, "message": "匹配数据源..."}}
        matched = self.source_matcher.match(parsed)
        scraper_configs = matched.get("scraper_configs", {})
        await asyncio.sleep(0.2)
        yield {"event": "stage", "data": {"stage": "matching", "progress": 30, "message": f"匹配到 {matched['total_sources']} 个数据源"}}

        # Stage 3: Scraper Execution
        scraper_fn = SCRAPER_REGISTRY.get(matched["data_type"])
        if not scraper_fn:
            yield {"event": "error", "data": {"message": f"Unknown data type: {matched['data_type']}"}}
            return

        all_results = []
        total_sources = len(scraper_configs)
        # 全局文件数配额：max_files 是全部数据源共享的总上限（0=不限）。
        global_max_files = max(int(getattr(req, "max_files", 0) or 0), 0)
        remaining_files = global_max_files or 0
        limit_reached: dict | None = None  # {reason, message, source}
        has_date_range = bool(getattr(req, "date_start", None)) or bool(getattr(req, "date_end", None))
        max_pages = max(int(getattr(req, "max_pages", 5) or 5), 1)

        for i, (src_key, src_config) in enumerate(scraper_configs.items()):
            if _is_cancelled():
                yield {"event": "cancelled", "data": {"task_id": task_id, "message": f"任务在爬取前被取消 ({src_key})"}}
                return
            if remaining_files == 0 and global_max_files > 0:
                # 前面数据源已消耗完全部配额 → 按顺序跳过剩余源
                logger.warning("File quota exhausted before %s; skipping remaining sources", src_key)
                for remaining_key in list(scraper_configs.keys())[i:]:
                    yield {"event": "source_result", "data": {
                        "source": remaining_key,
                        "sourceLabel": remaining_key.upper(),
                        "files_downloaded": 0,
                        "records": 0,
                        "mode": "skipped_file_limit",
                        "skipped": True,
                        "save_dir": "",
                        "message": "文件数配额已用尽，按顺序跳过该来源",
                    }}
                limit_reached = {
                    "reason": "file_limit_reached",
                    "message": f"已达到限制下载文件数（{global_max_files}）的全局配额，后续数据源自动取消",
                    "source": src_key,
                }
                break
            progress = 30 + int(50 * (i + 1) / max(total_sources, 1))
            await asyncio.sleep(0.3)
            yield {"event": "stage", "data": {"stage": "crawling", "progress": progress, "message": f"爬取中 [{i+1}/{total_sources}]: {src_key}", "source": src_key}}
            progress_queue: asyncio.Queue[dict] = asyncio.Queue()
            run_config = dict(src_config)
            # 传给当前源的配额 = 剩余配额（全局共享，按顺序消耗）
            if global_max_files > 0:
                run_config["max_files"] = remaining_files

            def _progress_callback(payload: dict) -> None:
                loop.call_soon_threadsafe(progress_queue.put_nowait, payload)

            run_config["progress_callback"] = _progress_callback
            try:
                task = asyncio.create_task(self.retry_handler.execute_with_retry(scraper_fn, run_config))
                while True:
                    if task.done() and progress_queue.empty():
                        break
                    try:
                        file_event = await asyncio.wait_for(progress_queue.get(), timeout=0.5)
                    except asyncio.TimeoutError:
                        continue

                    downloaded = int(file_event.get("downloaded_count", 0) or 0)
                    target = int(file_event.get("target_count", 0) or 0)
                    if target > 0:
                        progress_ratio = min(downloaded / max(target, 1), 1.0)
                        file_progress = progress + int((80 - progress) * progress_ratio)
                        message = f"已采集 {downloaded} / {target}"
                    else:
                        file_progress = progress
                        message = f"已采集 {downloaded} 个文件"
                    yield {
                        "event": "file_collected",
                        "data": {
                            "stage": "crawling",
                            "progress": file_progress,
                            "message": message,
                            "source": src_key,
                            "downloaded_count": downloaded,
                            "target_count": target,
                            "file": file_event.get("file"),
                        },
                    }
                result = await task
            except Exception as e:
                result = {"source": src_key, "files_downloaded": 0, "records": 0, "save_dir": "", "error": str(e)}
            all_results.append(result)
            yield {"event": "source_result", "data": result}

            # 更新全局剩余配额
            if global_max_files > 0:
                total_downloaded = sum(int(r.get("files_downloaded", 0) or 0) for r in all_results)
                remaining_files = max(0, global_max_files - total_downloaded)

            # 限制检测 1：日期范围内文件已全部在本地 → 取消采集，提示扩大日期范围
            downloaded_now = int(result.get("files_downloaded", 0) or 0)
            matched_now = int(result.get("matched_files", 0) or 0)
            existing_now = int(result.get("existing_files_skipped", 0) or 0)
            if (
                has_date_range
                and downloaded_now == 0
                and matched_now > 0
                and existing_now > 0
                and existing_now >= matched_now
            ):
                limit_reached = {
                    "reason": "date_range_covered",
                    "message": f"[{src_key}] 所选日期范围内文件已全部采集到本地，自动取消后续采集，请扩大日期范围",
                    "source": src_key,
                }
                break
            # 限制检测 2：已达到最大爬取页数且仍有更多数据 → 取消采集，提示扩大页数
            if result.get("pages_exhausted"):
                limit_reached = {
                    "reason": "max_pages_reached",
                    "message": f"[{src_key}] 已爬满最大页数（{max_pages} 页）但仍有数据，自动取消后续采集，请增大最大爬取页数",
                    "source": src_key,
                }
                break

            # If source found files but all already exist, show a scanning
            # progress message so the user sees activity rather than "stuck".
            if downloaded_now == 0:
                skipped = existing_now
                matched = matched_now or skipped
                if skipped > 0:
                    yield {"event": "stage", "data": {
                        "stage": "crawling", "progress": progress,
                        "message": f"[{src_key}] 扫描完成：命中 {matched} 份，已存在 {skipped} 份，无需重复下载",
                        "source": src_key,
                    }}
                elif matched > 0:
                    yield {"event": "stage", "data": {
                        "stage": "crawling", "progress": progress,
                        "message": f"[{src_key}] 扫描完成：命中 {matched} 份，本次无新文件",
                        "source": src_key,
                    }}

        if limit_reached:
            yield {"event": "limit_reached", "data": limit_reached}

        # Stage 4: Quality Assessment
        await asyncio.sleep(0.3)
        yield {"event": "stage", "data": {"stage": "assessing", "progress": 85, "message": "质量评估中..."}}
        quality_results = [self.quality_assessor.assess(r) for r in all_results]
        overall_quality = sum(q["quality_score"] for q in quality_results) / max(len(quality_results), 1)
        await asyncio.sleep(0.2)
        yield {"event": "stage", "data": {"stage": "assessing", "progress": 90, "message": f"质量评分: {overall_quality:.0%}"}}

        # Stage 5: Auto-trigger ETL
        await asyncio.sleep(0.3)
        yield {"event": "stage", "data": {"stage": "trigger_etl", "progress": 95, "message": "自动触发ETL流水线..."}}
        etl_triggers = []
        for result, qa in zip(all_results, quality_results):
            if qa["passed"]:
                etl_triggers.append({"source": result.get("source"), "auto_trigger": True})
        yield {"event": "stage", "data": {"stage": "trigger_etl", "progress": 98, "message": f"ETL触发完成: {len(etl_triggers)} 个数据源待处理"}}

        # Complete
        final_result = {
            "task_id": task_id,
            "status": "completed",
            "started_at": started_at,
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "mode": req.mode.value,
            "total_sources": total_sources,
            "total_files_downloaded": sum(r.get("files_downloaded", 0) for r in all_results),
            "total_records": sum(r.get("records", 0) for r in all_results),
            "quality_score": overall_quality,
            "etl_triggered": len(etl_triggers),
            "source_results": all_results,
            "limit_reached": limit_reached,
        }
        yield {"event": "complete", "data": final_result}
