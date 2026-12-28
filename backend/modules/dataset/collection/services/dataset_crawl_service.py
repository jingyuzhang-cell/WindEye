"""数据集采集服务层 — 任务生命周期、顺序子阶段执行、SSE 事件桥接.

蓝本：data_collection/crawl_service.py。差异：
- 任务带 domain；同域互斥（_active_by_domain → 409）
- 子阶段顺序执行（关键词逐个 / 投研来源逐个），非并发多源
- 事件契约多 domain 字段（models.py 与 data_collection 逐字段对齐）
- 超时按域默认（news 1800s / risk 3600s / research 7200s），
  env ``DATASET_CRAWL_TIMEOUT_SECONDS`` 全局覆盖；超时时 set 线程取消事件，
  靠爬虫内检查点自退（线程不可强杀）
- 线程取消信号独立为 threading.Event，由路由层在用户取消时同时置位
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import uuid
from datetime import datetime, timezone

from ..domains import DomainSpec, get_domain_dir, validate_domain
from ..models import (
    CrawlFile,
    DatasetCrawlTask,
    ScrapeResult,
    SourceProgress,
    make_file_downloaded_event,
    make_source_complete_event,
    make_source_progress_event,
    make_source_start_event,
    make_task_cancelled_event,
    make_task_complete_event,
    make_task_error_event,
    make_task_start_event,
)
from ..scrapers.cninfo_scraper import run_cninfo_scraper
from ..scrapers.invest_corpus_adapter import (
    SOURCE_LABELS as INVEST_SOURCE_LABELS,
    run_invest_scraper,
)
from ..scrapers.risk_event_exchange_adapter import (
    DEFAULT_SOURCES as RISK_EVENT_DEFAULT_SOURCES,
    RISK_EVENT_SOURCE_LABELS,
    run_risk_event_exchange_scraper,
)
from ..scrapers.sina_news_scraper import run_sina_news_scraper

logger = logging.getLogger(__name__)

SCRAPER_REGISTRY = {
    "cninfo": run_cninfo_scraper,
    "sina": run_sina_news_scraper,
    "invest": run_invest_scraper,
    "risk_event_exchange": run_risk_event_exchange_scraper,
}

_ENV_TIMEOUT = int(os.getenv("DATASET_CRAWL_TIMEOUT_SECONDS", "0") or 0)

# 同一域内，任务数限制
_MAX_TASKS = 200
_PRUNE_TO = 50


class DomainBusyError(RuntimeError):
    """同域已有任务在运行。"""


def _stage_timeout(spec: DomainSpec) -> int:
    """单子阶段超时秒数：env 覆盖 > 域默认；至少 60 秒。"""
    timeout = _ENV_TIMEOUT or spec.default_timeout_seconds or 600
    return max(60, int(timeout))


def build_stages(domain: str, config: dict) -> list[tuple[str, str]]:
    """把任务配置拆成 (子阶段名, 中文标签) 列表。

    - sina / cninfo：每个关键词一个子阶段（标签 = 关键词本身）
    - invest：每个数据来源一个子阶段（标签 = 来源中文名）
    """
    spec = validate_domain(domain)
    cfg = config or {}

    if spec.crawler_key in ("sina", "cninfo"):
        keywords = [k for k in (cfg.get("keywords") or []) if str(k).strip()]
        if not keywords:
            keywords = ["风险提示"] if spec.crawler_key == "cninfo" else [""]
        return [(str(k), str(k) or "全部财经滚动") for k in keywords]

    if spec.crawler_key == "invest":
        selected = [s for s in (cfg.get("sources") or []) if str(s).strip()]
        if not selected:
            from ..scrapers.invest_corpus_adapter import list_invest_sources
            selected = [s["name"] for s in list_invest_sources()]
        return [(name, INVEST_SOURCE_LABELS.get(name, name)) for name in selected]

    if spec.crawler_key == "risk_event_exchange":
        selected = [s for s in (cfg.get("sources") or []) if str(s).strip()]
        if not selected:
            selected = list(RISK_EVENT_DEFAULT_SOURCES)
        return [(name, RISK_EVENT_SOURCE_LABELS.get(name, name)) for name in selected]

    return []


def _scrape_stage(
    domain: str,
    spec: DomainSpec,
    task_id: str,
    stage: str,
    stage_label: str,
    config: dict,
    cancel_event: threading.Event | None,
    progress_queue: asyncio.Queue | None,
    loop,
) -> ScrapeResult:
    """线程内执行单个子阶段爬虫，把回调桥接到异步事件队列。

    经 asyncio.to_thread 调用。爬虫保持纯粹：不知道 SSE / FastAPI 的存在。
    """
    scraper = SCRAPER_REGISTRY[spec.crawler_key]
    save_dir = get_domain_dir(domain)

    def _bridge(payload: dict) -> None:
        if progress_queue is None or loop is None:
            return
        try:
            if payload.get("file"):
                # 文件事件
                info = payload["file"]
                loop.call_soon_threadsafe(
                    progress_queue.put_nowait,
                    make_file_downloaded_event(
                        task_id=task_id,
                        domain=domain,
                        file=CrawlFile(
                            source=stage,
                            source_label=stage_label,
                            file_name=str(info.get("fileName", "")),
                            file_path=str(info.get("filePath", "")),
                            size_bytes=int(info.get("sizeBytes", 0) or 0),
                            collected_at=datetime.now(timezone.utc).isoformat(),
                            is_existing=bool(info.get("isExisting", False)),
                        ),
                    ),
                )
            else:
                # 进度事件（爬虫报告的是累计值，直接透传）
                loop.call_soon_threadsafe(
                    progress_queue.put_nowait,
                    make_source_progress_event(
                        task_id=task_id,
                        domain=domain,
                        progress=SourceProgress(
                            source=stage,
                            source_label=stage_label,
                            status="running",
                            page=int(payload.get("page", 0) or 0),
                            total_pages=int(payload.get("totalPages", 0) or 0),
                            scanned=int(payload.get("scanned", 0) or 0),
                            matched=int(payload.get("matched", 0) or 0),
                            downloaded=int(payload.get("downloaded", 0) or 0),
                            skipped=int(payload.get("skipped", 0) or 0),
                            failed=int(payload.get("failed", 0) or 0),
                            message=str(payload.get("message", "")),
                        ),
                    ),
                )
        except Exception:
            logger.debug("Progress bridge failed", exc_info=True)

    try:
        run_config = dict(config or {})
        run_config["save_dir"] = str(save_dir)
        run_config["progress_callback"] = _bridge
        run_config["_cancel_event"] = cancel_event
        if spec.crawler_key == "invest":
            run_config["sources"] = [stage]
        elif spec.crawler_key == "risk_event_exchange":
            # EKG 交易所爬虫按 source 分发；keywords 保留为可选证券代码/简称过滤
            run_config["source"] = stage
        else:
            run_config["keywords"] = [stage]

        legacy = scraper(run_config)

        cancelled = bool(legacy.get("cancelled"))
        error = legacy.get("error")
        downloaded = int(legacy.get("files_downloaded", 0) or 0)
        matched = int(legacy.get("matched_files", 0) or 0)
        existing = int(legacy.get("existing_files_skipped", 0) or 0)
        failed = int(legacy.get("failed", 0) or 0)

        files = [
            CrawlFile(
                source=stage,
                source_label=stage_label,
                file_name=str(f.get("fileName", "")),
                file_path=str(f.get("filePath", "")),
                size_bytes=int(f.get("sizeBytes", 0) or 0),
                collected_at=str(f.get("collectedAt", datetime.now(timezone.utc).isoformat())),
                is_existing=bool(f.get("isExisting", False)),
            )
            for f in (legacy.get("files") or [])
        ]

        status = "cancelled" if cancelled else ("failed" if error else "completed")
        progress = SourceProgress(
            source=stage,
            source_label=stage_label,
            status=status,
            scanned=matched,
            matched=matched,
            downloaded=downloaded,
            skipped=existing,
            failed=failed,
            message=(
                f"已取消：下载 {downloaded}，已存在 {existing}（部分结果已保留）"
                if cancelled
                else (error or f"完成：下载 {downloaded}，匹配 {matched}，已存在 {existing}，失败 {failed}")
            ),
        )

        return ScrapeResult(
            source=stage,
            source_label=stage_label,
            status=status,
            files=files,
            progress=progress,
            error=error,
            mode=str(legacy.get("mode", "")),
            matched_files=matched,
            existing_files_skipped=existing,
        )

    except Exception as exc:
        logger.exception("Dataset scraper stage %s/%s failed", domain, stage)
        return ScrapeResult(
            source=stage,
            source_label=stage_label,
            status="failed",
            error=str(exc),
            mode="error",
        )


class DatasetCrawlService:
    """数据集采集任务管理（顺序子阶段执行 + 同域互斥）。"""

    def __init__(self):
        self._tasks: dict[str, DatasetCrawlTask] = {}
        self._active_by_domain: dict[str, str] = {}  # domain → 运行中 task_id

    # ── 任务管理 ───────────────────────────────────────────────────

    def create_task(self, domain: str, sources: list[str], config: dict) -> DatasetCrawlTask:
        spec = validate_domain(domain)
        if spec.crawler_key is None:
            raise ValueError(f"数据域 '{domain}' 不支持爬虫采集，仅支持手动导入")
        if domain in self._active_by_domain:
            raise DomainBusyError(
                f"数据域 '{domain}' 已有采集任务在运行 (taskId={self._active_by_domain[domain]})"
            )

        task_id = f"ds_{uuid.uuid4().hex[:12]}"
        task = DatasetCrawlTask(
            task_id=task_id,
            domain=domain,
            sources=list(sources),
            config=dict(config or {}),
        )
        self._tasks[task_id] = task

        if len(self._tasks) > _MAX_TASKS:
            oldest = sorted(
                self._tasks.keys(),
                key=lambda tid: self._tasks[tid].started_at or "",
            )
            for tid in oldest[:_PRUNE_TO]:
                if self._tasks.get(tid) and self._tasks[tid].status != "running":
                    self._tasks.pop(tid, None)

        return task

    def get_task(self, task_id: str) -> DatasetCrawlTask | None:
        return self._tasks.get(task_id)

    def list_tasks(self, limit: int = 20, domain: str | None = None) -> list[dict]:
        tasks = sorted(
            (t for t in self._tasks.values() if domain is None or t.domain == domain),
            key=lambda t: t.started_at or t.completed_at or "",
            reverse=True,
        )
        return [
            {
                "taskId": t.task_id,
                "domain": t.domain,
                "sources": t.sources,
                "status": t.status,
                "startedAt": t.started_at,
                "completedAt": t.completed_at,
                "sourceCount": len(t.results),
                "totalFiles": sum(len(r.files) for r in t.results.values()),
            }
            for t in tasks[:limit]
        ]

    # ── 执行 ───────────────────────────────────────────────────────

    async def run(
        self,
        task: DatasetCrawlTask,
        event_queue: asyncio.Queue,
        cancel_event: asyncio.Event,
        thread_cancel: threading.Event,
    ) -> dict[str, ScrapeResult]:
        """顺序执行各子阶段，向事件队列推送 SSE 事件。"""
        spec = validate_domain(task.domain)
        task.mark_running()
        loop = asyncio.get_running_loop()
        self._active_by_domain[task.domain] = task.task_id

        def _is_cancelled() -> bool:
            return cancel_event.is_set() or thread_cancel.is_set()

        try:
            event_queue.put_nowait(
                make_task_start_event(task.task_id, task.domain, task.sources, task.config)
            )

            if _is_cancelled():
                task.mark_cancelled()
                event_queue.put_nowait(make_task_cancelled_event(task.task_id, task.domain))
                return {}

            stage_timeout = _stage_timeout(spec)

            for stage, stage_label in zip(task.sources, self._stage_labels(task)):
                if _is_cancelled():
                    break

                event_queue.put_nowait(
                    make_source_start_event(task.task_id, task.domain, stage, stage_label)
                )
                event_queue.put_nowait(
                    make_source_progress_event(
                        task.task_id,
                        task.domain,
                        SourceProgress(
                            source=stage,
                            source_label=stage_label,
                            status="running",
                            message="启动中...",
                        ),
                    )
                )

                try:
                    result = await asyncio.wait_for(
                        asyncio.to_thread(
                            _scrape_stage,
                            task.domain,
                            spec,
                            task.task_id,
                            stage,
                            stage_label,
                            task.config,
                            thread_cancel,
                            event_queue,
                            loop,
                        ),
                        timeout=stage_timeout,
                    )
                except asyncio.TimeoutError:
                    # 线程不可强杀：置取消事件，靠爬虫内检查点自退
                    thread_cancel.set()
                    result = ScrapeResult(
                        source=stage,
                        source_label=stage_label,
                        status="failed",
                        error=f"子阶段超时（{stage_timeout} 秒），已请求爬虫在下一个检查点退出",
                        mode="timeout",
                    )
                except asyncio.CancelledError:
                    thread_cancel.set()
                    result = ScrapeResult(
                        source=stage,
                        source_label=stage_label,
                        status="cancelled",
                    )

                task.results[stage] = result
                event_queue.put_nowait(
                    make_source_complete_event(task.task_id, task.domain, result)
                )

            # ── 终态 ──
            any_result = bool(task.results)
            all_failed = any_result and all(
                r.status == "failed" for r in task.results.values()
            )

            if _is_cancelled():
                task.mark_cancelled()
                event_queue.put_nowait(
                    make_task_cancelled_event(task.task_id, task.domain)
                )
            elif all_failed:
                task.mark_failed()
                event_queue.put_nowait(
                    make_task_error_event(task.task_id, task.domain, "所有子阶段采集失败")
                )
            else:
                task.mark_completed()
                event_queue.put_nowait(
                    make_task_complete_event(task.task_id, task.domain, task.results)
                )

            return task.results

        finally:
            if self._active_by_domain.get(task.domain) == task.task_id:
                del self._active_by_domain[task.domain]

    def _stage_labels(self, task: DatasetCrawlTask) -> list[str]:
        """按 task.sources 顺序取子阶段中文标签。"""
        if task.domain == "research_advisory":
            return [INVEST_SOURCE_LABELS.get(s, s) for s in task.sources]
        if task.domain == "risk_event":
            return [RISK_EVENT_SOURCE_LABELS.get(s, s) for s in task.sources]
        return [s or "全部财经滚动" for s in task.sources]

    async def cancel(self, task_id: str, cancel_event: asyncio.Event,
                     thread_cancel: threading.Event) -> bool:
        """对运行中的任务发出取消信号（异步事件 + 线程事件同时置位）。"""
        task = self._tasks.get(task_id)
        if task is None or task.status != "running":
            return False
        cancel_event.set()
        thread_cancel.set()
        return True
