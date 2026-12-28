"""LLM 调用封装 — 移植自 IntelliData-Forge scripts/auto_pipeline.ts callDeepSeek.

- 复用全局 settings.LLM_API_KEY / LLM_BASE_URL / LLM_MODEL（backend/.env）
- 任何 Qwen / 非标准模型名统一重映射到 settings.LLM_MODEL（纯 DeepSeek 运行）
- 3 次重试 + 指数退避；thinking disabled；reasoning_content 永不作为数据返回
- 模块级 API 调用计数器，供任务统计
"""

from __future__ import annotations

import asyncio
import logging
import threading

from openai import AsyncOpenAI

from config.settings import settings

logger = logging.getLogger(__name__)

TEMPERATURE = 0.7
DEFAULT_MAX_TOKENS = 8192
MAX_RETRIES = 3
INITIAL_DELAY_SECONDS = 1.0
CALL_TIMEOUT_SECONDS = 180.0  # 批量增强单次 8192 token 生成耗时较长，放宽于原脚本的 25s

DEFAULT_SYSTEM_PROMPT = (
    "You are an elite NLP dataset engineer. Output ONLY final JSON/JSONL dataset records "
    "with Alpaca instruction fields: instruction, input, output. Never output reasoning, "
    "planning, analysis drafts, explanations, code fences, markdown wrapper, or markdown formatting."
)

# DeepSeek 官方模型名之外的（qwen-turbo / qwen-plus / deepseek-v4-flash 等）一律重映射
_KNOWN_MODELS = {"deepseek-chat", "deepseek-reasoner"}

# 首次 400 且报错提及 thinking 时置 False（兼容不支持该字段的网关）
_send_thinking_disabled = True
_thinking_lock = threading.Lock()


class ApiCallCounter:
    """线程安全的 API 调用计数器。"""

    def __init__(self) -> None:
        self._count = 0
        self._lock = threading.Lock()

    def increment(self) -> None:
        with self._lock:
            self._count += 1

    @property
    def value(self) -> int:
        with self._lock:
            return self._count

    def reset(self) -> None:
        with self._lock:
            self._count = 0


api_call_counter = ApiCallCounter()

_client: AsyncOpenAI | None = None


def get_client() -> AsyncOpenAI:
    """懒加载 AsyncOpenAI 单例（settings 已在 import 时加载 .env）。"""
    global _client
    if _client is None:
        _client = AsyncOpenAI(
            api_key=settings.LLM_API_KEY,
            base_url=settings.LLM_BASE_URL,
            timeout=CALL_TIMEOUT_SECONDS,
            max_retries=0,  # 重试在 call_llm 内自行控制
        )
    return _client


def resolve_model(model_override: str | None) -> str:
    """模型路由：qwen* / 未知型号 → settings.LLM_MODEL（对应原脚本强制重映射）。"""
    if not model_override:
        return settings.LLM_MODEL
    lowered = model_override.strip().lower()
    if lowered in _KNOWN_MODELS:
        return lowered
    if "qwen" in lowered:
        logger.info("模型 %s 已重映射为 %s（纯 DeepSeek 运行）", model_override, settings.LLM_MODEL)
    return settings.LLM_MODEL


async def call_llm(
    prompt: str,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    model_override: str | None = None,
    system_prompt_override: str | None = None,
    return_empty_on_reasoning_only: bool = False,
) -> str:
    """调用 LLM，失败重试 3 次（1s/2s/4s 退避）；全部失败抛 RuntimeError。

    - thinking disabled（400 兼容后自动去掉该参数重试）
    - 仅返回 message.content；reasoning_content 不作为数据（可按参返回空串）
    """
    global _send_thinking_disabled

    if not settings.LLM_API_KEY:
        raise RuntimeError("未配置 LLM_API_KEY（backend/.env），无法调用大模型")

    api_call_counter.increment()
    model = resolve_model(model_override)
    system_prompt = system_prompt_override or DEFAULT_SYSTEM_PROMPT
    client = get_client()

    last_error = ""
    for attempt in range(MAX_RETRIES + 1):
        try:
            kwargs: dict = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": prompt},
                ],
                "temperature": TEMPERATURE,
                "max_tokens": max_tokens,
            }
            with _thinking_lock:
                if _send_thinking_disabled:
                    kwargs["extra_body"] = {"thinking": {"type": "disabled"}}

            response = await client.chat.completions.create(**kwargs)
            choice = response.choices[0] if response.choices else None
            message = getattr(choice, "message", None) if choice else None
            content = (getattr(message, "content", None) or "").strip() if message else ""
            reasoning = (getattr(message, "reasoning_content", None) or "").strip() if message else ""

            if content:
                return content
            if reasoning:
                logger.warning(
                    "LLM 仅返回推理内容（长度 %d），不作为生成数据使用", len(reasoning)
                )
                if return_empty_on_reasoning_only:
                    return ""
                last_error = "模型仅返回 reasoning_content"
            else:
                last_error = f"模型返回空内容 (finish_reason={getattr(choice, 'finish_reason', 'unknown')})"

        except Exception as exc:  # noqa: BLE001 — 与原脚本一致：任何异常均退避重试
            message_text = str(exc)
            # 网关不支持 thinking 字段时去掉该参数并立即重试
            if "thinking" in message_text.lower():
                with _thinking_lock:
                    _send_thinking_disabled = False
                logger.warning("当前网关不支持 thinking 参数，已停用该参数")
                continue
            last_error = message_text
            logger.warning("LLM 调用异常 (尝试 %d/%d): %s", attempt + 1, MAX_RETRIES + 1, exc)

        if attempt < MAX_RETRIES:
            delay = INITIAL_DELAY_SECONDS * (2**attempt)
            await asyncio.sleep(delay)

    raise RuntimeError(f"LLM 调用及全部重试失败（模型 {model}）: {last_error}")
