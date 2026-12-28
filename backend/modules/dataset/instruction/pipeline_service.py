"""指令流水线编排 — 移植自 IntelliData-Forge scripts/auto_pipeline.ts run().

五阶段：解析 → 智能分块 → 文档智能路由 → 按域提示词多轮生成 →
11 策略批量增强 + LLM Critic 批量质检门 → SQLite 按域存储。

并发模型（对应原脚本双 PromisePool）：
- 请求池 asyncio.Semaphore(max_concurrent_requests=12) 限制 LLM 并发
- 分块池 asyncio.Semaphore(max_concurrent_chunks=2) 限制同时处理的分块数
断点续跑：processed_chunks 表（source=文件 relPath + chunk_index）。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..collection.domains import get_domain_dir, validate_domain
from . import store
from .chunker import smart_chunk
from .classifier import category_to_domain, classify_document
from .llm_client import api_call_counter, call_llm
from .parser import extract_text
from .prompts import (
    REPAIR_SYSTEM_PROMPT,
    build_batch_augmentation_prompt,
    build_batch_critic_prompt,
    build_generation_prompt,
    build_repair_prompt,
    depth_at,
    parse_batch_augmentation_response,
    parse_batch_critic_response,
    parse_jsonl,
    should_accept,
)

logger = logging.getLogger(__name__)

CONFIGS_DIR = Path(__file__).resolve().parent / "configs"

# 事件日志上限（防止长任务回放过大）
EVENT_LOG_LIMIT = 2000
# 单文件默认最多处理的未跑分块数（成本护栏）
DEFAULT_MAX_CHUNKS_PER_FILE = 20
# 批量增强解析失败时的降级重试策略数
AUGMENTATION_DEGRADE_STRATEGIES = 6

VALID_DOMAINS = {"news_sentiment", "risk_event", "research_advisory", "regulation"}

_profile_cache: dict[str, dict] = {}


class DomainBusyError(RuntimeError):
    """已有流水线任务运行中（全局单任务，共享 LLM 并发额度）。"""


class TaskNotFoundError(KeyError):
    """任务不存在。"""


def load_profile(domain: str) -> dict:
    """载入域提示词配置（configs/{domain}.json，带缓存）。"""
    if domain not in _profile_cache:
        path = CONFIGS_DIR / f"{domain}.json"
        if not path.is_file():
            raise FileNotFoundError(f"域配置缺失: {path}")
        _profile_cache[domain] = json.loads(path.read_text(encoding="utf-8"))
    return _profile_cache[domain]


def profile_summary(domain: str) -> dict:
    """域配置摘要（/domains 接口用，不含长文本）。"""
    profile = load_profile(domain)
    generation = profile["generation"]
    augmentation = profile["augmentation"]
    return {
        "domainName": profile.get("domain", ""),
        "roundsPerChunk": generation.get("rounds_per_chunk", 1),
        "generationsPerChunk": generation.get("generations_per_chunk", 3),
        "depthCount": len(generation.get("cognitive_depth_requirements", [])),
        "criticThreshold": augmentation.get("critic_threshold", 7.0),
        "parallelAugmentation": bool(augmentation.get("parallel_augmentation", True)),
        "strategies": [s["strategy"] for s in augmentation.get("stages", [])],
        "maxConcurrentRequests": profile.get("concurrency", {}).get("max_concurrent_requests", 12),
        "maxConcurrentChunks": profile.get("concurrency", {}).get("max_concurrent_chunks", 2),
        "rolePreview": generation.get("role", "")[:120],
    }


@dataclass
class FileEntry:
    domain: str        # 语料所在域目录（dataset_sources/<domain>/）
    rel_path: str      # 域目录内相对路径


@dataclass
class InstructionTask:
    task_id: str
    domain: str                         # 'auto' | 四域 key 之一（固定路由）
    files: list[FileEntry]
    overrides: dict = field(default_factory=dict)
    status: str = "pending"             # pending|running|completed|failed|cancelled
    started_at: str = ""
    completed_at: str = ""
    event_log: list[dict] = field(default_factory=list)
    stats: dict = field(default_factory=dict)

    def to_status(self) -> dict:
        return {
            "taskId": self.task_id,
            "domain": self.domain,
            "status": self.status,
            "files": [{"domain": f.domain, "relPath": f.rel_path} for f in self.files],
            "overrides": self.overrides,
            "startedAt": self.started_at,
            "completedAt": self.completed_at,
            "stats": self.stats,
        }


def _resolve_source_path(entry: FileEntry) -> Path:
    """把 (domain, relPath) 解析为 dataset_sources 内的绝对路径（防穿越）。"""
    validate_domain(entry.domain)
    domain_dir = get_domain_dir(entry.domain).resolve()
    target = (domain_dir / entry.rel_path).resolve()
    try:
        target.relative_to(domain_dir)
    except ValueError:
        raise ValueError(f"路径越界: {entry.rel_path!r} 不在域目录 {domain_dir} 内") from None
    return target


class InstructionPipelineService:
    """流水线服务（全局单实例，单活动任务）。"""

    def __init__(self) -> None:
        self._tasks: dict[str, InstructionTask] = {}

    # ── 任务管理 ─────────────────────────────────────────────────────

    def create_task(self, domain: str, files: list[FileEntry], overrides: dict) -> InstructionTask:
        if domain != "auto" and domain not in VALID_DOMAINS:
            raise ValueError(f"未知数据域 '{domain}'，可选: auto 或 {sorted(VALID_DOMAINS)}")
        if not files:
            raise ValueError("未选择任何语料文件")
        for entry in files:
            validate_domain(entry.domain)
            _resolve_source_path(entry)  # 提前校验路径合法性与存在性

        for task in self._tasks.values():
            if task.status in {"pending", "running"}:
                raise DomainBusyError(
                    f"已有指令流水线任务运行中 (taskId: {task.task_id})，请等待完成或取消后再启动"
                )

        task_id = f"iptask-{int(time.time() * 1000):x}-{len(self._tasks):03d}"
        task = InstructionTask(
            task_id=task_id, domain=domain, files=files, overrides=dict(overrides)
        )
        self._tasks[task_id] = task
        if len(self._tasks) > 50:  # 只保留最近 50 条任务记录
            for old_id in list(self._tasks)[:-50]:
                self._tasks.pop(old_id, None)
        return task

    def get_task(self, task_id: str) -> InstructionTask | None:
        return self._tasks.get(task_id)

    def list_tasks(self, limit: int = 20) -> list[dict]:
        return [t.to_status() for t in list(self._tasks.values())[-limit:]]

    def active_task(self) -> InstructionTask | None:
        """当前运行中的任务（全局单任务模型）。"""
        for task in self._tasks.values():
            if task.status in {"pending", "running"}:
                return task
        return None

    # ── 事件推送 ─────────────────────────────────────────────────────

    @staticmethod
    def _emit(task: InstructionTask, queue: asyncio.Queue, event: str, data: dict) -> None:
        payload = {"event": event, "data": data}
        task.event_log.append(payload)
        if len(task.event_log) > EVENT_LOG_LIMIT:
            del task.event_log[: len(task.event_log) - EVENT_LOG_LIMIT]
        queue.put_nowait(payload)

    # ── 主流程 ───────────────────────────────────────────────────────

    async def run(self, task: InstructionTask, queue: asyncio.Queue,
                  cancel_event: asyncio.Event) -> None:
        """执行流水线（由路由层包装为后台任务调用）。"""
        overrides = task.overrides
        rounds_override = int(overrides.get("roundsPerChunk") or 0) or None
        generations_override = int(overrides.get("generationsPerChunk") or 0) or None
        strategies_override = overrides.get("strategies") or None
        critic_threshold_override = overrides.get("criticThreshold")
        skip_critic = bool(overrides.get("skipCritic", False))
        max_chunks = int(overrides.get("maxChunks") or 0) or DEFAULT_MAX_CHUNKS_PER_FILE

        stats = {
            "files": 0, "filesSkipped": 0, "chunksProcessed": 0,
            "generated": 0, "augmented": 0, "rejected": 0,
            "duplicates": 0, "apiCalls": 0, "elapsedSeconds": 0.0,
        }
        task.stats = stats
        task.status = "running"
        start_time = time.time()
        api_call_counter.reset()

        self._emit(task, queue, "task_start", {
            "taskId": task.task_id,
            "domain": task.domain,
            "files": [{"domain": f.domain, "relPath": f.rel_path} for f in task.files],
            "fileCount": len(task.files),
            "overrides": {
                "roundsPerChunk": rounds_override, "generationsPerChunk": generations_override,
                "strategies": strategies_override, "criticThreshold": critic_threshold_override,
                "skipCritic": skip_critic, "maxChunks": max_chunks,
            },
        })

        try:
            for file_entry in task.files:
                if cancel_event.is_set():
                    break
                await self._process_file(
                    task, queue, cancel_event, file_entry, stats,
                    rounds_override, generations_override, strategies_override,
                    critic_threshold_override, skip_critic, max_chunks,
                )

            stats["elapsedSeconds"] = round(time.time() - start_time, 1)
            stats["apiCalls"] = api_call_counter.value

            if cancel_event.is_set():
                task.status = "cancelled"
                self._emit(task, queue, "task_cancelled", {"taskId": task.task_id, "stats": stats})
            else:
                task.status = "completed"
                self._emit(task, queue, "task_complete", {"taskId": task.task_id, "stats": stats})
        except Exception as exc:  # noqa: BLE001 — 顶层兜底，转为 task_error 事件
            logger.exception("Instruction pipeline task %s failed", task.task_id)
            stats["elapsedSeconds"] = round(time.time() - start_time, 1)
            stats["apiCalls"] = api_call_counter.value
            task.status = "failed"
            self._emit(task, queue, "task_error", {
                "taskId": task.task_id, "error": str(exc), "stats": stats,
            })
        finally:
            from datetime import datetime, timezone

            task.completed_at = datetime.now(timezone.utc).isoformat()

    # ── 单文件处理 ───────────────────────────────────────────────────

    async def _process_file(
        self,
        task: InstructionTask,
        queue: asyncio.Queue,
        cancel_event: asyncio.Event,
        entry: FileEntry,
        stats: dict,
        rounds_override: int | None,
        generations_override: int | None,
        strategies_override: list[str] | None,
        critic_threshold_override: float | None,
        skip_critic: bool,
        max_chunks: int,
    ) -> None:
        file_name = Path(entry.rel_path).name

        self._emit(task, queue, "file_start", {
            "taskId": task.task_id, "fileName": file_name,
            "domainFolder": entry.domain, "relPath": entry.rel_path,
        })

        # 1. 解析文本
        try:
            path = _resolve_source_path(entry)
            parsed = await asyncio.to_thread(extract_text, path)
        except ValueError as exc:
            stats["filesSkipped"] += 1
            self._emit(task, queue, "file_error", {
                "fileName": file_name, "error": str(exc),
            })
            return

        # 2. 智能分块
        chunks, decision = await asyncio.to_thread(smart_chunk, parsed["text"])
        self._emit(task, queue, "file_chunked", {
            "fileName": file_name, "charCount": parsed["charCount"],
            "chunkCount": len(chunks), "strategy": decision.strategy,
            "reason": decision.reason, "confidence": round(decision.confidence, 3),
        })

        # 3. 智能路由（固定域则跳过分类）
        if task.domain != "auto":
            domain = task.domain
            routed_by = "pinned"
        else:
            category = await classify_document(parsed["text"], file_name)
            domain = category_to_domain(category)
            routed_by = "auto"
        self._emit(task, queue, "file_classified", {
            "fileName": file_name, "domain": domain, "routedBy": routed_by,
        })

        # 4. 载入域配置 + 覆盖参数
        profile = load_profile(domain)
        generation_cfg = profile["generation"]
        augmentation_cfg = profile["augmentation"]
        rounds_per_chunk = rounds_override or int(generation_cfg.get("rounds_per_chunk", 1))
        generations_per_chunk = generations_override or int(
            generation_cfg.get("generations_per_chunk", 3)
        )
        max_tokens = int(generation_cfg.get("max_tokens", 8192))
        depth_reqs = generation_cfg.get("cognitive_depth_requirements", []) or ["高质量专业推理"]

        stages = [
            {"strategy": s["strategy"], "order": i + 1, "params": s.get("params", {})}
            for i, s in enumerate(augmentation_cfg.get("stages", []))
        ]
        if strategies_override:
            wanted = {s for s in strategies_override if s}
            stages = [s for s in stages if s["strategy"] in wanted]
        if not stages:
            stats["filesSkipped"] += 1
            self._emit(task, queue, "file_error", {
                "fileName": file_name, "error": "过滤后无可用增强策略",
            })
            return

        critic_threshold = float(
            critic_threshold_override
            if critic_threshold_override is not None
            else augmentation_cfg.get("critic_threshold", 7.0)
        )
        critic_requirements = augmentation_cfg.get("critic_requirements", [])
        models_cfg = profile.get("models", {})
        concurrency_cfg = profile.get("concurrency", {})
        request_sem = asyncio.Semaphore(int(concurrency_cfg.get("max_concurrent_requests", 12)))
        chunk_sem = asyncio.Semaphore(int(concurrency_cfg.get("max_concurrent_chunks", 2)))

        # 5. 断点续跑过滤
        processed_keys = store.get_processed_chunk_keys(domain)
        unprocessed = [c for c in chunks if (entry.rel_path, c.index) not in processed_keys]
        if not unprocessed:
            stats["filesSkipped"] += 1
            self._emit(task, queue, "file_skipped", {
                "fileName": file_name, "reason": "所有分块均已处理过（断点续跑跳过）",
            })
            return
        if len(unprocessed) > max_chunks:
            self._emit(task, queue, "file_note", {
                "fileName": file_name,
                "message": f"待处理分块 {len(unprocessed)} 个，本次限制处理前 {max_chunks} 个（maxChunks 护栏）",
            })
            unprocessed = unprocessed[:max_chunks]

        file_generated = 0
        file_augmented = 0
        file_rejected = 0

        async def _run_chunk(chunk) -> None:
            nonlocal file_generated, file_augmented, file_rejected
            chunk_generated = 0
            chunk_augmented = 0
            chunk_rejected = 0
            async with chunk_sem:
                for r_idx in range(rounds_per_chunk):
                    if cancel_event.is_set():
                        return
                    current_depth = depth_at(depth_reqs, chunk.index, rounds_per_chunk, r_idx)
                    self._emit(task, queue, "chunk_start", {
                        "fileName": file_name, "chunkIndex": chunk.index + 1,
                        "totalChunks": len(chunks), "round": r_idx + 1,
                        "rounds": rounds_per_chunk, "depth": current_depth,
                    })

                    # 基础指令生成
                    gen_prompt = build_generation_prompt(
                        generation_cfg.get("role", ""),
                        generation_cfg.get("task_template", ""),
                        generations_per_chunk,
                        current_depth,
                        chunk.text,
                    )
                    try:
                        async with request_sem:
                            gen_content = await call_llm(
                                gen_prompt, max_tokens, models_cfg.get("generator"),
                                return_empty_on_reasoning_only=True,
                            )
                        items = parse_jsonl(gen_content)
                        if not items:
                            self._emit(task, queue, "chunk_note", {
                                "fileName": file_name, "chunkIndex": chunk.index + 1,
                                "message": "解析结果为空，启动二次格式纠偏生成",
                            })
                            async with request_sem:
                                repair_content = await call_llm(
                                    build_repair_prompt(
                                        gen_content, chunk.text, current_depth,
                                        generations_per_chunk,
                                    ),
                                    max_tokens, models_cfg.get("generator"),
                                    system_prompt_override=REPAIR_SYSTEM_PROMPT,
                                )
                            items = parse_jsonl(repair_content)
                    except RuntimeError as exc:
                        self._emit(task, queue, "chunk_note", {
                            "fileName": file_name, "chunkIndex": chunk.index + 1,
                            "message": f"基础指令生成失败: {exc}",
                        })
                        continue

                    for item in items:
                        original_meta = {
                            "source": file_name,
                            "chunkIndex": chunk.index,
                            "type": "original",
                            "cognitiveDepth": current_depth,
                            "roundIndex": r_idx,
                        }
                        sample_id = store.insert_sample(
                            domain, item["instruction"], item["input"], item["output"],
                            original_meta,
                        )
                        if sample_id is not None:
                            chunk_generated += 1
                            self._emit(task, queue, "sample_saved", {
                                "domain": domain, "sampleId": sample_id,
                                "fileName": file_name, "chunkIndex": chunk.index + 1,
                                "type": "original", "instruction": item["instruction"][:80],
                            })
                        else:
                            stats["duplicates"] += 1

                        # 批量增强（单次调用生成全部策略变体）
                        variants = await self._augment(
                            task, queue, request_sem, item, stages,
                            models_cfg.get("augmentor"), max_tokens, file_name, chunk.index,
                        )
                        if not variants:
                            continue

                        # 质检门：skip_critic 直接保存，否则批量 Critic 打分
                        if skip_critic:
                            for variant in variants:
                                meta = {
                                    "source": file_name, "chunkIndex": chunk.index,
                                    "type": f"augmented_{variant['strategy']}",
                                    "cognitiveDepth": current_depth, "roundIndex": r_idx,
                                }
                                vid = store.insert_sample(
                                    domain, variant["item"]["instruction"],
                                    variant["item"]["input"], variant["item"]["output"], meta,
                                )
                                if vid is not None:
                                    chunk_augmented += 1
                                    self._emit(task, queue, "sample_saved", {
                                        "domain": domain, "sampleId": vid,
                                        "fileName": file_name, "chunkIndex": chunk.index + 1,
                                        "type": meta["type"],
                                        "instruction": variant["item"]["instruction"][:80],
                                    })
                                else:
                                    stats["duplicates"] += 1
                            continue

                        critic_prompt = build_batch_critic_prompt(
                            item, variants, current_depth, critic_requirements,
                        )
                        try:
                            async with request_sem:
                                critic_content = await call_llm(
                                    critic_prompt, max_tokens, models_cfg.get("critic"),
                                )
                            scores = parse_batch_critic_response(critic_content)
                        except RuntimeError as exc:
                            scores = None
                            self._emit(task, queue, "chunk_note", {
                                "fileName": file_name, "chunkIndex": chunk.index + 1,
                                "message": f"Critic 批量评估失败: {exc}",
                            })

                        if not scores:
                            chunk_rejected += len(variants)
                            continue

                        thresholds = {
                            "semantic": critic_threshold,
                            "instruction": critic_threshold,
                            "augmentation": 5.0,
                            "overall": critic_threshold,
                        }
                        for score in scores:
                            variant = (
                                variants[score["index"]]
                                if 0 <= score["index"] < len(variants) else None
                            )
                            if variant is None:
                                continue
                            if should_accept(score, thresholds):
                                meta = {
                                    "source": file_name, "chunkIndex": chunk.index,
                                    "type": f"augmented_{variant['strategy']}",
                                    "criticScore": score,
                                    "cognitiveDepth": current_depth, "roundIndex": r_idx,
                                }
                                vid = store.insert_sample(
                                    domain, variant["item"]["instruction"],
                                    variant["item"]["input"], variant["item"]["output"], meta,
                                )
                                if vid is not None:
                                    chunk_augmented += 1
                                    self._emit(task, queue, "sample_saved", {
                                        "domain": domain, "sampleId": vid,
                                        "fileName": file_name, "chunkIndex": chunk.index + 1,
                                        "type": meta["type"],
                                        "instruction": variant["item"]["instruction"][:80],
                                        "criticScore": score.get("overallQuality"),
                                    })
                                else:
                                    stats["duplicates"] += 1
                            else:
                                chunk_rejected += 1
                                self._emit(task, queue, "sample_rejected", {
                                    "fileName": file_name, "chunkIndex": chunk.index + 1,
                                    "type": f"augmented_{variant['strategy']}",
                                    "reason": score.get("reason", ""),
                                    "overallQuality": score.get("overallQuality"),
                                })

                # 分块各轮完成且产生了数据 → 标记已处理（断点续跑）
                if chunk_generated + chunk_augmented > 0:
                    store.add_processed_chunks(domain, [(entry.rel_path, chunk.index)], task.task_id)
                    stats["chunksProcessed"] += 1
                    self._emit(task, queue, "chunk_complete", {
                        "fileName": file_name, "chunkIndex": chunk.index + 1,
                        "generated": chunk_generated, "augmented": chunk_augmented,
                        "rejected": chunk_rejected,
                    })
                    file_generated += chunk_generated
                    file_augmented += chunk_augmented
                    file_rejected += chunk_rejected

        await asyncio.gather(*(_run_chunk(c) for c in unprocessed))

        stats["generated"] += file_generated
        stats["augmented"] += file_augmented
        stats["rejected"] += file_rejected
        stats["files"] += 1
        stats["apiCalls"] = api_call_counter.value

        self._emit(task, queue, "file_complete", {
            "fileName": file_name, "domain": domain,
            "generated": file_generated, "augmented": file_augmented,
            "rejected": file_rejected, "elapsedApiCalls": api_call_counter.value,
        })

    # ── 批量增强（含降级重试） ───────────────────────────────────────

    async def _augment(
        self,
        task: InstructionTask,
        queue: asyncio.Queue,
        request_sem: asyncio.Semaphore,
        item: dict,
        stages: list[dict],
        augmentor_model: str | None,
        max_tokens: int,
        file_name: str,
        chunk_index: int,
    ) -> list[dict] | None:
        """批量增强调用；解析失败自动降级为前 N 个策略重试一次。"""
        attempts = [stages]
        if len(stages) > AUGMENTATION_DEGRADE_STRATEGIES:
            attempts.append(stages[:AUGMENTATION_DEGRADE_STRATEGIES])

        for attempt_no, attempt_stages in enumerate(attempts):
            try:
                async with request_sem:
                    content = await call_llm(
                        build_batch_augmentation_prompt(item, attempt_stages),
                        max_tokens, augmentor_model,
                    )
                variants = parse_batch_augmentation_response(content)
                if variants:
                    return variants
            except RuntimeError as exc:
                self._emit(task, queue, "chunk_note", {
                    "fileName": file_name, "chunkIndex": chunk_index + 1,
                    "message": f"批量数据增强失败: {exc}",
                })
                return None
            if attempt_no == 0 and len(attempts) > 1:
                self._emit(task, queue, "chunk_note", {
                    "fileName": file_name, "chunkIndex": chunk_index + 1,
                    "message": (
                        f"批量增强解析失败（{len(stages)} 策略可能超出输出上限），"
                        f"降级为前 {AUGMENTATION_DEGRADE_STRATEGIES} 策略重试一次"
                    ),
                })
        return None

    # ── 分块预览（/preview/chunk 接口用，不调用 LLM） ────────────────

    async def preview_chunks(self, files: list[FileEntry], sample_count: int = 3) -> list[dict]:
        """解析 + 分块预览（不路由、不生成）。"""
        results: list[dict] = []
        for entry in files[:10]:  # 预览上限 10 个文件
            file_name = Path(entry.rel_path).name
            try:
                path = _resolve_source_path(entry)
                parsed = await asyncio.to_thread(extract_text, path)
                chunks, decision = await asyncio.to_thread(smart_chunk, parsed["text"])
                results.append({
                    "fileName": file_name,
                    "domainFolder": entry.domain,
                    "relPath": entry.rel_path,
                    "charCount": parsed["charCount"],
                    "pageCount": parsed["pageCount"],
                    "chunkCount": len(chunks),
                    "decision": {
                        "strategy": decision.strategy,
                        "reason": decision.reason,
                        "confidence": round(decision.confidence, 3),
                        "params": decision.params,
                        "documentType": decision.features.documentType if decision.features else "",
                    },
                    "sampleChunks": [
                        {
                            "index": c.index,
                            "chars": len(c.text),
                            "semanticScore": round(c.semanticScore, 2),
                            "heading": c.heading,
                            "preview": c.text[:200],
                        }
                        for c in chunks[:sample_count]
                    ],
                })
            except ValueError as exc:
                results.append({
                    "fileName": file_name, "relPath": entry.rel_path,
                    "domainFolder": entry.domain, "error": str(exc),
                })
        return results
